/* The doughnut planet's workshop (docs/design/torus-worlds.md): a torus-shaped
   world, its map the strip unrolled from the doughnut, wrapping east to west
   round the hole and north to south round the tube. The server reckons its
   gravity, spin and sunlight (world/torus_world.py); this sheet reads out
   what follows from the shape alone, and the candidates carry the rest.
   It walks Ring Create's steps (planar-steps.js: Shape & spin, Sun and
   seasons, Terrain, Candidates, Build) beside the doughnut drawn to scale
   (shape-previews.js). Every field keeps its name and the request is the
   one the single-page sheet sent. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  // A figure as the reader's language writes it (web/formatting.js): "1.803 km"
  // in German, not the device's "1,803"; an English interface is unchanged.
  const figure = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(Number(value), options, null);
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };
  /* world/torus_world.py PRESETS: Sandberg's Earth-mass doughnut, a thin
     ring, a fat torus and a ring round an inner sea. */
  const PRESETS = {
    earthlike: {torus_major_km: 6114, torus_aspect: 2.04, torus_density_gcc: 5.51,
      torus_landform: 'continental', target_land_fraction: 0.3, axial_tilt_deg: 23.44},
    thin: {torus_major_km: 6366, torus_aspect: 8, torus_density_gcc: 5.5,
      torus_landform: 'continental', target_land_fraction: 0.35, axial_tilt_deg: 23.44},
    fat: {torus_major_km: 5000, torus_aspect: 1.5, torus_density_gcc: 5.5,
      torus_landform: 'continental', target_land_fraction: 0.3, axial_tilt_deg: 23.44},
    inner_sea: {torus_major_km: 6000, torus_aspect: 2.5, torus_density_gcc: 5.5,
      torus_landform: 'inner_sea', target_land_fraction: 0.45, axial_tilt_deg: 23.44},
  };
  /* By R / r, the doughnut physics gives (world/torus_world.py
     tube_shape and equilibrium_hours; neither depends on the size): its
     day at 5.5 g/cm³ (it scales as one over the square root of the
     density), and its tube's level section (world/torus_shape.py), in
     units of its mean radius r: how much wider than tall, the reach of
     the outer and inner equators from the tube's centre, the way round
     over 2 pi, the surface over a round tube's, and the curvature of the
     outer end over the inner's (below 1 the narrow end faces the hole).
     Fatter than 2.04 no fluid ring stands and the section eases back to
     round; above an aspect of 3 a real ring beads into moons (Dyson
     1893). The candidates carry the exact figures. */
  const SPIN_ASPECTS = [1.1, 1.2, 1.35, 1.5, 1.75, 2, 2.04, 2.25, 2.5, 3, 4, 5, 6, 8, 10, 12];
  const SPIN_HOURS = [1.9094, 1.9972, 2.1373, 2.2848, 2.5424, 2.811, 2.8549, 2.9628, 3.1502, 3.5588, 4.3948,
    5.2228, 6.0379, 7.6334, 9.1911, 10.7189];
  const TUBE = {
    wide: [1, 1.101, 1.2667, 1.4535, 1.8282, 2.3193, 2.4114, 1.8554, 1.6028, 1.3771, 1.2053, 1.1342, 1.0962,
      1.0576, 1.039, 1.0283],
    outer: [1, 1.0582, 1.1441, 1.2283, 1.3645, 1.4952, 1.5155, 1.3502, 1.26, 1.1708, 1.0968, 1.0644, 1.0466,
      1.0283, 1.0192, 1.014],
    inner: [1, 1.0707, 1.1742, 1.2748, 1.4361, 1.5891, 1.6128, 1.3772, 1.2732, 1.1765, 1.099, 1.0656, 1.0473,
      1.0286, 1.0194, 1.0141],
    perimeter: [1, 1.0024, 1.0139, 1.0336, 1.0803, 1.1399, 1.1504, 1.0722, 1.0419, 1.0192, 1.0065, 1.003, 1.0016,
      1.0006, 1.0003, 1.0001],
    area: [1, 1.002, 1.0119, 1.0292, 1.0716, 1.1269, 1.1368, 1.07, 1.0412, 1.0191, 1.0065, 1.003, 1.0016, 1.0006,
      1.0003, 1.0001],
    point: [1, 0.728, 0.645, 0.62, 0.608, 0.605, 0.605, 0.854, 0.92, 0.962, 0.984, 0.991, 0.995, 0.998, 0.999,
      0.999],
  };
  const BEAD_ASPECT = 3;
  const EARTH_MASS_KG = 5.972e24;
  const EARTH_AREA_KM2 = 5.1007e8;

  /* A table's value at an aspect, linear between its rows in log aspect. */
  function byAspect(rows, aspect) {
    const a = Math.min(Math.max(Number(aspect) || 3, SPIN_ASPECTS[0]), SPIN_ASPECTS[SPIN_ASPECTS.length - 1]);
    let i = 1;
    while (i < SPIN_ASPECTS.length - 1 && SPIN_ASPECTS[i] < a) i += 1;
    const [x0, x1] = [Math.log(SPIN_ASPECTS[i - 1]), Math.log(SPIN_ASPECTS[i])];
    const share = (Math.log(a) - x0) / (x1 - x0);
    return rows[i - 1] + (rows[i] - rows[i - 1]) * share;
  }

  function equilibriumHours(aspect, density) {
    return byAspect(SPIN_HOURS, aspect) * Math.sqrt(5.5 / (Number(density) || 5.5));
  }

  /* What the shape alone gives: its tube's mean radius and section, the
     two circumferences, the way round the tube, the ground's area, its
     mass and the spin that holds it. `tube_scale` is the author's scale
     of the section's departure from round (1 physics', 0 round), read
     here as a straight scale of the table's departures. */
  function shape({major_km, aspect, density_gcc, tube_scale = 1}) {
    const minor = major_km / aspect;
    const tau = 2 * Math.PI;
    const volume = 2 * Math.PI ** 2 * major_km * 1e3 * (minor * 1e3) ** 2;
    const scale = Number.isFinite(tube_scale) ? Math.min(Math.max(tube_scale, 0), 3) : 1;
    const tube = key => 1 + scale * (byAspect(TUBE[key], aspect) - 1);
    const point = tube('point');
    return {
      minor_km: minor, outer_km: tau * (major_km + minor * tube('outer')),
      inner_km: tau * (major_km - minor * tube('inner')),
      tube_km: tau * minor * tube('perimeter'), area_km2: 4 * Math.PI ** 2 * major_km * minor * tube('area'),
      mass_earths: density_gcc * 1000 * volume / EARTH_MASS_KG, spin_hours: equilibriumHours(aspect, density_gcc),
      beads: aspect > BEAD_ASPECT, wide_by: tube('wide'),
      point: point < 0.99 ? 'inward' : point > 1.01 ? 'outward' : 'neither',
      fluid: aspect >= 2.04,
    };
  }

  /* The workshop's steps, in order, each with its lead
     (web/planar-steps.js walks them). */
  const STEPS = [
    ['shape', 'Shape & spin', ['A torus-shaped planet. Its map is the doughnut unrolled: it wraps east to west round the hole and north to south round the tube.',
      'Set how big it is, how fat its tube is and how it spins.']],
    ['sun', 'Sun and seasons', ['Choose how bright its star is, how far its axis tilts and how long its year runs.']],
    ['terrain', 'Terrain', ['Choose how the land lies round the doughnut and how much of it there is.']],
    ['candidates', 'Candidates', ['Search seeds to compare doughnuts made from these settings, or go on to Build without choosing one.']],
    ['build', 'Build', ['Name the doughnut, choose who lives on it, and build it.']],
  ];

  function open(source = null) {
    const dialogId = source?.edit ? 'torus-edit-dialog' : source ? 'torus-variant-dialog' : 'torus-dialog';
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
    const form = element('form');
    const main = element('div');
    main.className = 'ring-steps-main';
    const brief = element('div');
    brief.className = 'ringworld-brief';
    const results = element('section');
    results.className = 'ringworld-results';
    results.dataset.step = 'candidates';
    main.append(brief, results);
    let group;
    function section(title, step) {
      group = element('fieldset');
      group.dataset.step = step;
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
      const precision = step === 'any' ? globalThis.AtlasFormatting?.decimalStep(value, min) ?? step : step;
      Object.assign(input, {type: 'number', value, min, max, step: precision, required: value !== ''});
      return field(name, title, input);
    }
    function choice(name, title, rows) {
      const select = element('select');
      for (const [value, label] of rows) select.add(new Option(t(label), value));
      return field(name, title, select);
    }

    // Simple or Advanced holds for every settings step.
    group = element('div');
    group.className = 'ring-depth';
    group.dataset.step = 'shape sun terrain';
    brief.append(group);
    const depth = choice('controls', 'Settings', [['simple', 'Simple'], ['advanced', 'Advanced']]);
    /* 1 · Shape & spin */
    section('Doughnut', 'shape');
    const preset = choice('torus_preset', 'Doughnut preset', [['earthlike', 'Earthlike torus'],
      ['thin', 'Thin ring'], ['fat', 'Fat torus'], ['inner_sea', 'Inner sea'], ['custom', 'Custom']]);
    // Each preset's doughnut to scale, small, beside the menu.
    const pictures = globalThis.AtlasShapePreviews?.presetPictures(preset, (host, key) => {
      const {torus_major_km: major_km, torus_aspect: aspect, torus_density_gcc: density_gcc} = PRESETS[key];
      const facts = shape({major_km, aspect, density_gcc});
      globalThis.AtlasShapePreviews.drawTorus(host, {major_km, aspect, outer_km: facts.outer_km,
        inner_km: facts.inner_km, wide_by: facts.wide_by}, {bare: true});
    });
    const major = number('torus_major_km', 'Major radius R (km)', 6114, 500, 6366, 'any');
    const aspect = number('torus_aspect', 'Aspect R / r', 2.04, 1.1, 12, 'any');
    const density = number('torus_density_gcc', 'Density (g/cm³)', 5.51, 1, 12, 'any');
    const tubeShape = choice('torus_tube', 'Tube shape', [['physical', 'The level shape physics gives'],
      ['override', 'Author override']]);
    const tubeScale = number('torus_tube_scale', 'Departure from round (0 round, 1 physics, up to 3)', 1, 0, 3, 'any');
    section('Spin', 'shape');
    const spin = choice('torus_spin', 'Spin', [['linked', 'The spin that holds its shape'], ['override', 'Author override']]);
    const hours = number('torus_spin_hours', 'Day length (hours)', '', 1, 2000, 'any');
    const note = field('torus_physics_note', 'Lore explanation (optional)', element('input'));
    note.maxLength = 500;
    /* 2 · Sun and seasons */
    section('Sun and seasons', 'sun');
    const star = choice('torus_star', 'Starlight', [['earth', 'Earthlike sunlight'], ['custom', 'Custom']]);
    const flux = number('stellar_irradiance_wm2', 'Incident light (W/m²)', 1361, 50, 6000, 'any');
    const tilt = number('axial_tilt_deg', 'Axial tilt (°)', 23.44, 0, 90, 'any');
    const year = number('torus_year_earth_days', 'Year (Earth days)', 365.25, 10, 5000, 'any');
    /* 3 · Terrain */
    section('Terrain', 'terrain');
    const landform = choice('torus_landform', 'Terrain pattern', [['continental', 'Continents anywhere'],
      ['inner_sea', 'A sea round the inner equator'], ['outer_band', 'A band round the outer equator'],
      ['archipelago', 'Island chains']]);
    const strength = number('torus_pattern_strength', 'Pattern strength (0–1)', .75, 0, 1, 'any');
    number('craton_warp', 'Coastline distortion (0–0.5)', .115, 0, .5, 'any');
    number('max_orogeny_m', 'Mountain uplift (m)', 6100, 500, 12000, 'any');
    const land = number('target_land_fraction', 'Land share', 0.3, 0.05, 0.9, 'any');
    /* 4 · Candidates */
    section('Search', 'candidates');
    group.classList.add('ring-wide');
    choice('detail', 'Detail', [['sketch', 'Sketch'], ['quick', 'Quick'], ['full', 'Full']]);
    const seed = number('seed', 'Seed', '', 0, 2147483647, 1);
    const batch = choice('count', 'Search depth', [['3', '3'], ['6', '6'], ['9', '9']]);
    /* 5 · Build */
    section('Name and peoples', 'build');
    const name = field('name', 'Name', element('input'));
    name.maxLength = 120;
    choice('civilisation', 'Settlements', [['full', 'Generated towns'], ['authored', 'Only the places I place'],
      ['none', 'No peoples — a physical world']]);
    choice('realm_source', 'Realms', [['generated', 'Generated realms'], ['authored', 'Only the realms I draw']]);
    choice('generated_languages', 'Languages', [['yes', 'Generate languages'], ['no', 'None']]);
    choice('generated_lore', 'Suggested lore', [['suggestions', 'Suggest lore for me'], ['none', 'None: I bring my own lore']]);

    // The doughnut itself, beside every step: to scale from above and side
    // on, what follows from its shape, and the chosen candidate's strip.
    const stageHost = element('aside');
    stageHost.className = 'ring-stage shape-preview';
    stageHost.id = dialogId + '-preview';
    stageHost.setAttribute('aria-label', t('The doughnut planet'));
    const reading = element('output');
    reading.className = 'torus-reading';
    reading.setAttribute('aria-live', 'polite');
    const warning = element('output');
    warning.className = 'ringworld-engineering';
    warning.setAttribute('aria-live', 'polite');
    const strip = element('figure');
    strip.className = 'shape-preview-candidate';
    strip.hidden = true;
    const stripImage = element('img');
    stripImage.alt = '';
    const stripCaption = element('figcaption');
    strip.append(stripImage, stripCaption);
    stageHost.append(reading, warning, strip);
    const control = key => form.elements[key] || brief.querySelector('[name=' + key + ']');
    const advancedFields = () => [density, spin, tubeShape, year, ...['craton_warp', 'max_orogeny_m'].map(control)];
    const format = value => figure(value, {maximumSignificantDigits: 4});
    let steps = null;

    function refresh() {
      const advanced = depth.value === 'advanced';
      for (const input of advancedFields()) input.parentElement.hidden = !advanced;
      const overridden = advanced && spin.value === 'override';
      hours.disabled = !overridden;
      hours.required = overridden;
      hours.parentElement.hidden = !overridden;
      const tubeOverridden = advanced && tubeShape.value === 'override';
      tubeScale.disabled = !tubeOverridden;
      tubeScale.parentElement.hidden = !tubeOverridden;
      note.parentElement.hidden = !overridden && !tubeOverridden;
      flux.disabled = star.value !== 'custom';
      flux.parentElement.hidden = flux.disabled;
      strength.disabled = landform.value === 'continental';
      strength.parentElement.hidden = strength.disabled;
      const facts = shape({major_km: major.valueAsNumber, aspect: aspect.valueAsNumber,
        density_gcc: density.valueAsNumber, tube_scale: tubeOverridden ? tubeScale.valueAsNumber : 1});
      if (!overridden) {
        hours.value = Number.isFinite(facts.spin_hours) ? String(facts.spin_hours) : '';
        hours.step = globalThis.AtlasFormatting?.decimalStep(hours.value, hours.min) ?? 'any';
      }
      reading.textContent = Number.isFinite(facts.minor_km) ? t('Tube radius {minor} km · outer equator {outer} km · inner equator {inner} km · round the tube {tube} km · {area}× Earth’s area · {mass} Earth masses · day {hours} h', {
        minor: format(facts.minor_km), outer: format(facts.outer_km), inner: format(facts.inner_km),
        tube: format(facts.tube_km), area: format(facts.area_km2 / EARTH_AREA_KM2), mass: format(facts.mass_earths),
        hours: format(overridden && hours.valueAsNumber > 0 ? hours.valueAsNumber : facts.spin_hours),
      }) : '';
      if (Number.isFinite(facts.wide_by)) reading.textContent += ' · ' + tubeReading(facts);
      const lines = [];
      if (!facts.fluid && !tubeOverridden) {
        lines.push(t('Fatter than R / r = 2.04 no doughnut of fluid rock can stand: its own pull would close the hole. The map eases its tube toward round.'));
      }
      if (facts.beads) lines.push(t('Thinner than R / r = 3, a real ring would bead into moons (Dyson 1893). The map holds it together.'));
      if (overridden && hours.valueAsNumber > 0 && hours.valueAsNumber < facts.spin_hours) {
        lines.push(t('Faster than its own spin the outer equator grows lighter, and too fast flings it off.'));
      }
      warning.textContent = lines.join(' · ');
      globalThis.AtlasShapePreviews?.drawTorus(stageHost, {major_km: major.valueAsNumber, tube_km: facts.tube_km, tilt: tilt.valueAsNumber || 0,
        aspect: aspect.valueAsNumber, outer_km: facts.outer_km, inner_km: facts.inner_km, wide_by: facts.wide_by});
      // A fieldset whose every field is put away goes with them.
      for (const set of brief.querySelectorAll('fieldset')) {
        set.toggleAttribute('data-empty', ![...set.children].some(child => child.tagName !== 'LEGEND' && !child.hidden));
      }
      pictures?.sync();
      steps?.summarise();
    }
    /* The section in a phrase: "tube 38% wider than tall, its narrow end
       toward the hole". */
    function tubeReading(facts) {
      const percent = Math.round((facts.wide_by - 1) * 100);
      if (percent < 1) return t('tube round');
      if (facts.point === 'inward') return t('tube {percent}% wider than tall, its narrow end toward the hole', {percent});
      if (facts.point === 'outward') return t('tube {percent}% wider than tall, its narrow end outward', {percent});
      return t('tube {percent}% wider than tall', {percent});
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
    form.append(main, stageHost, footer);
    dialog.append(header, form);
    document.body.append(dialog);

    /* Build's summary: each earlier step in a line, with the way back. */
    let chosen = null;
    const said = input => input.selectedOptions?.[0]?.textContent || input.value;
    steps = window.AtlasPlanarSteps.attach({dialog, form, header, close, main, brief, footer, submit,
      story: {shape: 'torus', saved: source?.settings, presets: {torus_preset: PRESETS}},
      label: 'Doughnut planet steps', summaryTitle: 'Your doughnut', steps: STEPS, edit: source?.edit,
      rows: () => ({
        shape: [said(preset), t('R {major} km · R / r {aspect}', {major: format(major.valueAsNumber || 0),
          aspect: format(aspect.valueAsNumber || 0)}), said(spin)],
        sun: [star.value === 'custom' ? t('{flux} W/m²', {flux: format(flux.valueAsNumber || 0)}) : said(star),
          t('Axial tilt {tilt}°', {tilt: format(tilt.valueAsNumber || 0)})],
        terrain: [said(landform), t('Land share {share}%', {share: Math.round((land.valueAsNumber || 0) * 100)})],
        candidates: [chosen ? t('Selected seed {seed}', {seed: chosen.seed})
          : seed.value ? t('Seed {seed}', {seed: seed.value}) : t('A new random seed')],
      }),
      onReveal: input => {
        if (input.closest('label')?.hidden && depth.value !== 'advanced') {
          depth.value = 'advanced';
          refresh();
        }
      }});

    function payload() {
      const {name, seed, detail, torus_preset: _preset, count, controls: _controls, torus_spin, torus_tube, ...settings} = Object.fromEntries(new FormData(form));
      const spinOwn = torus_spin !== 'override' || depth.value !== 'advanced';
      const tubeOwn = torus_tube !== 'override' || depth.value !== 'advanced';
      if (spinOwn) settings.torus_spin_hours = 0;
      if (tubeOwn) settings.torus_tube_scale = 1;
      if (spinOwn && tubeOwn) settings.torus_physics_note = '';
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'torus_landform', 'torus_physics_note', 'torus_star'].includes(key)) {
          settings[key] = Number(settings[key]);
        }
      }
      return {kind: 'torus', name, detail, settings, ...(seed === '' ? {} : {seed: Number(seed)})};
    }

    const status = element('p');
    const workshop = window.AtlasPlanarWorkshop.attach({edit: source?.edit, torus: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload, onRender: ({selected, candidates}) => {
        // The strip of the chosen candidate, or the first one found.
        chosen = selected;
        const row = selected || candidates[0];
        strip.hidden = !row;
        if (row) {
          stripImage.src = row.image;
          stripCaption.textContent = t('Seed {seed}', {seed: row.seed}) + ' · ' + t('Strip');
        }
        steps.summarise();
      }});
    steps.adopt(status);
    function apply(values) {
      for (const [key, value] of Object.entries(values)) {
        const field = control(key);
        if (!field || value == null) continue;
        field.value = value;
        if (field.type === 'number' && field.step !== '1') {
          field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
        }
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
      if (saved.torus_major_km && saved.torus_minor_km) values.torus_aspect = saved.torus_major_km / saved.torus_minor_km;
      if (saved.year_length_days && saved.day_length_hours) {
        values.torus_year_earth_days = saved.year_length_days * saved.day_length_hours / 24;
      }
      values.torus_spin = saved.torus_spin_hours ? 'override' : 'linked';
      values.torus_tube = saved.torus_tube_scale != null && Number(saved.torus_tube_scale) !== 1 ? 'override' : 'physical';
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

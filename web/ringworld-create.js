/* The ring's dimensions are the length and width of its unrolled inner floor. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };

  function open(source = null) {
    const dialogId = source ? 'ringworld-variant-dialog' : 'ringworld-dialog';
    const existing = document.getElementById(dialogId);
    if (existing) {
      if (!existing.open) {
        existing.showModal();
        existing.dispatchEvent(new Event('refresh-globes'));
      }
      return;
    }
    const dialog = element('dialog');
    dialog.id = dialogId;
    dialog.className = 'flat-world-dialog ringworld-workshop';
    dialog.setAttribute('aria-labelledby', dialogId + '-title');
    const heading = element('h2', 'Ringworld workshop');
    heading.id = dialogId + '-title';
    const description = element('p', 'The inner belt wraps from east to west. Its two rims bound the map.');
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
    function button(label, action) {
      const node = element('button', label);
      node.type = 'button';
      node.className = 'btn btn-ghost';
      node.addEventListener('click', action);
      return node;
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
    section('Habitat');
    const recipes = {
      garden: {ring_landform: 'continental', target_land_fraction: .35, ring_daylight: '0.5',
        ring_screens: 1, ring_rim_height_m: 1500, stellar_irradiance_wm2: 700},
      ocean: {ring_landform: 'archipelago', target_land_fraction: .18, ring_daylight: '0.5',
        ring_screens: 2, ring_rim_height_m: 800, stellar_irradiance_wm2: 760},
      highland: {ring_landform: 'spine', target_land_fraction: .64, ring_daylight: '0.75',
        ring_screens: 3, ring_rim_height_m: 3600, stellar_irradiance_wm2: 520},
      twilight: {ring_landform: 'strait', target_land_fraction: .45, ring_daylight: '0.25',
        ring_screens: 8, ring_rim_height_m: 2400, stellar_irradiance_wm2: 1100},
      braided: {ring_landform: 'braided', target_land_fraction: .42, ring_daylight: '0.5',
        ring_screens: 4, ring_rim_height_m: 1000, stellar_irradiance_wm2: 720},
    };
    const recipe = choice('recipe', 'Habitat preset', [['garden', 'Garden belt'], ['ocean', 'Ocean belt'],
      ['highland', 'Highland belt'], ['twilight', 'Twilight belt'], ['braided', 'Braided belt'], ['custom', 'Custom']]);
    const circumference = number('flat_width_km', 'Circumference (km)', 12000, 1000, 40000, 'any');
    const width = number('flat_height_km', 'Belt width (km)', 2000, 500, 20000, 'any');
    const gravity = number('gravity', 'Surface gravity (m/s²)', 9.80665, 0.5, 40, 'any');
    const physics = choice('physics', 'Habitat physics', [['linked', 'Linked dimensions and spin'], ['override', 'Author override']]);
    const radiusInput = number('radius', 'Radius (km)', '', 0.000001, 1e9, 'any');
    const periodInput = number('period', 'Spin period (hours)', '', 0.000001, 1e9, 'any');
    const rpm = number('rpm', 'Revolutions per minute', '', 0.00000000001, 1e7, 'any');
    const speed = number('speed', 'Rim speed (km/s)', '', 0.00000000001, 1e12, 'any');
    for (const input of [radiusInput, periodInput, rpm, speed]) input.required = true;
    const note = field('ring_physics_note', 'Lore explanation (optional)', element('input'));
    note.maxLength = 500;
    choice('rotation_direction', 'Spin direction', [['prograde', 'Prograde'], ['retrograde', 'Retrograde']]);
    number('ring_rim_height_m', 'Rim height (m)', 1500, 0, 8000, 'any');
    number('ring_rim_sea_percent', 'Sea inside each rim (% of belt width)', 2, 0, 8, 'any');
    section('Lighting');
    const light = choice('ring_light_source', 'Light source', [['central', 'Central lamp'], ['orbital', 'Orbiting a star'], ['distributed', 'Local lighting infrastructure']]);
    const brightness = choice('brightness', 'Light intensity', [['custom', 'Custom'], ['400', 'Arctic summer light · 400 W/m²'],
      ['700', 'Bright afternoon · 700 W/m²'], ['1000', 'Sahara noon · 1,000 W/m²'], ['1361', 'Earth orbit · 1,361 W/m²']]);
    const flux = number('stellar_irradiance_wm2', 'Incident light (W/m²)', 700, 50, 6000, 'any');
    choice('ring_daylight', 'Lighting', [
      ['0.5', 'Equal day and night'], ['0.25', 'Long nights'], ['0.75', 'Long days'],
      ['1', 'Continuous daylight'], ['custom', 'Custom'],
    ]);
    const screens = number('ring_screens', 'Shadow screens', 1, 1, 32, 1);
    const fraction = number('custom_daylight', 'Daylight fraction', 0.5, 0.1, 1, 'any');
    number('day_length_hours', 'Lighting cycle (hours)', 24, 1, 2000, 'any');
    section('Terrain');
    const globe = choice('ring_globe', 'Terrain source', [['', 'Generate terrain']]);
    const inclination = number('ring_inclination_deg', 'Great-circle inclination (°)', 0, 0, 180, 'any');
    const node = number('ring_node_deg', 'Ascending node longitude (°)', 0, -180, 180, 'any');
    async function listGlobes() {
      try {
        const response = await fetch('/api/worlds?terrain_globes=1');
        if (!response.ok) throw new Error();
        const listing = await response.json();
        const selected = globe.value;
        const selectedName = globe.selectedOptions[0]?.text || selected;
        globe.options.length = 1;
        for (const saved of listing.worlds) globe.add(new Option(saved.name, saved.id));
        if (selected && !Array.from(globe.options).some(option => option.value === selected)) {
          const missing = new Option(selectedName, selected);
          missing.disabled = true;
          globe.add(missing);
          workshop.reset();
        }
        globe.value = selected;
        refresh();
      } catch {
        status.textContent = t('Could not load the saved globes.');
      }
    }
    const landform = choice('ring_landform', 'Terrain pattern', [['continental', 'Continental belt'],
      ['archipelago', 'Island chains'], ['spine', 'Continental spine'], ['strait', 'Central strait'],
      ['braided', 'Braided ridges']]);
    const sectors = number('ring_sectors', 'Repeats around the belt', 4, 1, 24, 1);
    const strength = number('ring_pattern_strength', 'Pattern strength (0–1)', .75, 0, 1, 'any');
    number('craton_warp', 'Coastline distortion (0–0.5)', .115, 0, .5, 'any');
    number('max_orogeny_m', 'Mountain uplift (m)', 6100, 500, 12000, 'any');
    number('flat_wind_turn_deg', 'Wind deflection (°)', 0, -85, 85, 'any');
    number('target_land_fraction', 'Land share', 0.35, 0.05, 0.9, 'any');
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
    reading.setAttribute('aria-live', 'polite');
    const advancedFields = [physics, radiusInput, periodInput, rpm, speed, gravity,
      brief.querySelector('[name=rotation_direction]'), flux, brief.querySelector('[name=ring_rim_sea_percent]'),
      ...['craton_warp', 'max_orogeny_m', 'flat_wind_turn_deg'].map(key => brief.querySelector('[name=' + key + ']'))];
    // The form is assembled below; find controls through the brief until then.
    function refresh(changed) {
      const advanced = depth.value === 'advanced';
      for (const input of advancedFields) input.parentElement.hidden = !advanced;
      const overridden = physics.value === 'override';
      const tau = 2 * Math.PI;
      let radius = circumference.valueAsNumber / tau;
      if (changed === radiusInput && !overridden) {
        radius = radiusInput.valueAsNumber;
        if (radius > 0) circumference.value = String(radius * tau);
      } else if (overridden && radiusInput.value) radius = radiusInput.valueAsNumber;
      let hours = tau * Math.sqrt(radius * 1000 / gravity.valueAsNumber) / 3600;
      if (changed === rpm) hours = 1 / (rpm.valueAsNumber * 60);
      else if (changed === speed) hours = tau * radius / (3600 * speed.valueAsNumber);
      else if (changed === periodInput || (overridden && periodInput.value)) hours = periodInput.valueAsNumber;
      if (!overridden && [periodInput, rpm, speed].includes(changed) && hours > 0) {
        gravity.value = String(radius * 1000 * (tau / (hours * 3600)) ** 2);
      }
      for (const [input, value] of [[radiusInput, radius], [periodInput, hours],
        [rpm, 1 / (60 * hours)], [speed, tau * radius / (3600 * hours)]]) {
        if (input !== changed) input.value = Number.isFinite(value) ? String(Number(value.toPrecision(12))) : '';
      }
      note.parentElement.hidden = !advanced || !overridden;
      if (changed === light && light.value === 'orbital' && brightness.value === '700') flux.value = '1361';
      if (changed === brightness && brightness.value !== 'custom') flux.value = brightness.value;
      if (changed !== brightness) brightness.value = ['400','700','1000','1361'].includes(flux.value) ? flux.value : 'custom';
      flux.parentElement.hidden = !advanced && brightness.value !== 'custom';
      for (const key of ['target_land_fraction', 'max_orogeny_m', 'craton_warp']) {
        const field = form.elements[key];
        field.disabled = Boolean(globe.value);
        field.parentElement.hidden = field.disabled || (!advanced && advancedFields.includes(field));
      }
      if (changed === depth && !advanced && advancedFields.some(field => !field.checkValidity() && field.parentElement.hidden)) {
        depth.value = 'advanced';
        refresh();
        return;
      }
      const natural = light.value === 'orbital';
      for (const input of [form.elements.ring_daylight, form.elements.day_length_hours]) {
        input.disabled = natural;
        input.parentElement.hidden = natural;
      }
      for (const input of [inclination, node]) {
        input.disabled = !globe.value;
        input.parentElement.hidden = input.disabled;
      }
      globe.setCustomValidity(globe.selectedOptions[0]?.disabled ? t('Choose a saved globe with terrain.') : '');
      landform.disabled = Boolean(globe.value);
      landform.parentElement.hidden = Boolean(globe.value);
      for (const input of [sectors, strength]) {
        input.disabled = Boolean(globe.value) || landform.value === 'continental';
        input.parentElement.hidden = input.disabled;
      }
      width.max = Math.min(20000, circumference.valueAsNumber / 2) || 20000;
      screens.disabled = natural || form.elements.ring_daylight.value === '1';
      screens.parentElement.hidden = natural || screens.disabled;
      fraction.disabled = natural || form.elements.ring_daylight.value !== 'custom';
      fraction.parentElement.hidden = natural || fraction.disabled;
      const format = value => value.toLocaleString(undefined, {maximumSignificantDigits: 4});
      reading.textContent = Number.isFinite(hours) ? t('Radius {radius} km · spin period {hours} h', {
        radius: format(radius), hours: format(hours),
      }) : '';
      if (overridden && hours > 0 && radius > 0) {
        const acceleration = radius * 1000 * (tau / (hours * 3600)) ** 2;
        reading.textContent += ' · ' + t('Gravity from spin: {spin} m/s² · effective gravity: {gravity} m/s²', {
          spin: format(acceleration), gravity: format(gravity.valueAsNumber),
        });
      }
    }
    const header = element('header');
    header.className = 'panel-title-row';
    const close = button('Close', () => dialog.close());
    close.className = 'icon-btn';
    close.setAttribute('data-panel-close', '');
    close.setAttribute('aria-label', t('Close Ringworld workshop'));
    close.title = t('Close Ringworld workshop');
    close.textContent = '×';
    header.append(heading, close);
    const submit = element('button', 'Build ringworld');
    submit.type = 'submit';
    submit.className = 'btn btn-primary';
    const footer = element('div');
    footer.className = 'ringworld-footer';
    footer.append(submit);
    form.append(brief, results, footer);
    dialog.append(header, description, reading, form);
    document.body.append(dialog);

    function payload() {
      const {name, seed, detail, custom_daylight, recipe, count, controls, brightness, physics, radius, period, rpm, speed, ...settings} = Object.fromEntries(new FormData(form));
      if (physics === 'override') {
        settings.ring_spin_hours = Number(period);
        settings.ring_radius_km = Number(radius);
      } else settings.ring_physics_note = '';
      if (settings.ring_daylight === 'custom') settings.ring_daylight = custom_daylight;
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'rotation_direction', 'ring_landform', 'ring_globe', 'ring_light_source', 'ring_physics_note'].includes(key)) {
          settings[key] = Number(settings[key]);
        }
      }
      return {kind: 'ringworld', name, detail, settings, ...(seed === '' ? {} : {seed: Number(seed)})};
    }

    const status = element('p');
    const workshop = window.AtlasPlanarWorkshop.attach({ring: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload});
    brief.addEventListener('input', event => {
      if (event.target === recipe && recipes[recipe.value]) {
        for (const [key, value] of Object.entries(recipes[recipe.value])) form.elements[key].value = value;
      } else if (event.target.name in recipes.garden) recipe.value = 'custom';
      refresh(event.target);
      if (['controls', 'physics', 'ring_physics_note', 'brightness', 'ring_light_source', 'period', 'rpm', 'speed', 'name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'gravity', 'rotation_direction', 'ring_daylight', 'ring_screens', 'custom_daylight',
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg'].includes(event.target.name)) return;
      workshop.reset();
    });
    if (source) dialog.addEventListener('close', () => dialog.remove(), {once: true});
    if (source) {
      const values = {...source.settings, seed: source.seed, detail: source.detail, recipe: 'custom'};
      values.controls = 'advanced';
      values.physics = values.ring_spin_hours || values.ring_radius_km ? 'override' : 'linked';
      if (values.ring_spin_hours) values.period = values.ring_spin_hours;
      if (values.ring_radius_km) values.radius = values.ring_radius_km;
      if (values.ring_globe) globe.add(new Option(values.ring_globe, values.ring_globe));
      values.generated_languages = values.generated_languages === false ? 'no' : 'yes';
      if (![0.25, 0.5, 0.75, 1].includes(values.ring_daylight)) {
        values.custom_daylight = values.ring_daylight;
        values.ring_daylight = 'custom';
      }
      for (const [key, value] of Object.entries(values)) {
        if (form.elements[key] && value != null) form.elements[key].value = value;
      }
    }
    refresh();
    dialog.showModal();
    dialog.addEventListener('refresh-globes', listGlobes);
    listGlobes();
  }
  window.AtlasRingworldCreate = Object.freeze({open});
})();

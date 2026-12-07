/* The ring's dimensions are the length and width of its unrolled inner floor. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };
  /* The habitat's engineering, as world/ringworld.py reckons it for a built
     ring (air_retained, engineering): the share of an isothermal
     atmosphere below the rim walls' tops in the spin's falling gravity, and
     the specific strength the spinning floor's hoop tension asks (rim speed
     squared). Create assumes a 15 Celsius belt before the ring is built. */
  const AIR_MOLAR_KG = 0.0289644;
  const GAS_CONSTANT = 8.314462618;
  const AIR_HELD_WARNING = 0.99;
  const NOMINAL_SURFACE_K = 288.15;
  const MATERIALS = [['steel', 2.5e5], ['kevlar', 2.5e6], ['carbon_fibre', 3.5e6], ['nanotubes', 4.7e7]];
  const MATERIAL_WORDS = {
    steel: 'High-strength steel', kevlar: 'Aramid fibre', carbon_fibre: 'Carbon fibre',
    nanotubes: 'Carbon nanotubes', beyond: 'Beyond known materials',
  };
  function habitatPhysics({radius_km, gravity, rim_m, speed_kms, temperature_k = NOMINAL_SURFACE_K}) {
    const radius = radius_km * 1000;
    const rst = GAS_CONSTANT * temperature_k / AIR_MOLAR_KG;
    let held = 0;
    if (rim_m >= radius) held = 1;
    else if (rim_m > 0) {
      const potential = gravity * (rim_m - rim_m * rim_m / (2 * radius));
      held = -Math.expm1(-potential / rst) / -Math.expm1(-gravity * radius / (2 * rst));
    }
    const need = (speed_kms * 1000) ** 2;
    return {
      air_retained: held, air_warning: held < AIR_HELD_WARNING, closed_ends: rim_m >= radius,
      scale_height_km: rst / gravity / 1000, hoop_specific_strength_jkg: need,
      material: (MATERIALS.find(([, strength]) => strength >= need) || ['beyond'])[0],
    };
  }
  /* Rings by size. A habitat cylinder a few km across, lit through its sky
     windows; a ring a few thousand km round; and the largest ring the map
     holds, with what the simulation can and cannot show at that size. */
  const SCALES = {
    habitat: {flat_width_km: 25.1327412, flat_height_km: 12, gravity: 9.80665, ring_rim_height_m: 4000,
      ring_light_source: 'distributed', max_orogeny_m: 500, ring_transit_kmh: 120, ring_rim_sea_percent: 2},
    ring: {flat_width_km: 12000, flat_height_km: 2000, gravity: 9.80665, ring_rim_height_m: 50000,
      ring_light_source: 'central', max_orogeny_m: 6100, ring_transit_kmh: 600, ring_rim_sea_percent: 2},
    huge: {flat_width_km: 40000, flat_height_km: 8000, gravity: 9.80665, ring_rim_height_m: 50000,
      ring_light_source: 'central', max_orogeny_m: 9000, ring_transit_kmh: 3000, ring_rim_sea_percent: 2},
  };
  const DETAIL_CELLS = {sketch: 360 * 180, quick: 720 * 360, full: 1440 * 720};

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
    const scale = choice('scale', 'Habitat scale', [['ring', 'Mid-sized ring'], ['habitat', 'Small habitat cylinder'],
      ['huge', 'Huge ring']]);
    const scaleNote = element('p');
    scaleNote.className = 'field-note';
    scaleNote.setAttribute('aria-live', 'polite');
    group.append(scaleNote);
    const recipes = {
      garden: {ring_landform: 'continental', target_land_fraction: .35, ring_daylight: '0.5',
        ring_screens: 1, stellar_irradiance_wm2: 700},
      ocean: {ring_landform: 'archipelago', target_land_fraction: .18, ring_daylight: '0.5',
        ring_screens: 2, stellar_irradiance_wm2: 760},
      highland: {ring_landform: 'spine', target_land_fraction: .64, ring_daylight: '0.75',
        ring_screens: 3, stellar_irradiance_wm2: 520},
      twilight: {ring_landform: 'strait', target_land_fraction: .45, ring_daylight: '0.25',
        ring_screens: 8, stellar_irradiance_wm2: 1100},
      braided: {ring_landform: 'braided', target_land_fraction: .42, ring_daylight: '0.5',
        ring_screens: 4, stellar_irradiance_wm2: 720},
    };
    const recipe = choice('recipe', 'Habitat preset', [['garden', 'Garden belt'], ['ocean', 'Ocean belt'],
      ['highland', 'Highland belt'], ['twilight', 'Twilight belt'], ['braided', 'Braided belt'], ['custom', 'Custom']]);
    const circumference = number('flat_width_km', 'Circumference (km)', 12000, 5, 40000, 'any');
    const dimensionNote = element('p');
    dimensionNote.className = 'field-note';
    dimensionNote.setAttribute('role', 'status');
    dimensionNote.hidden = true;
    group.append(dimensionNote);
    const width = number('flat_height_km', 'Belt width (km)', 2000, 5, 20000, 'any');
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
    const air = choice('ring_air_holder', 'Air held by', [['walls', 'Rim walls'], ['field', 'A transparent field']]);
    const rim = number('ring_rim_height_m', 'Rim height (m)', 50000, 0, 2000000, 'any');
    number('ring_rim_sea_percent', 'Sea inside each rim (% of belt width)', 2, 0, 8, 'any');
    const transit = number('ring_transit_kmh', 'Rim transit speed (km/h)', 600, 0, 20000, 'any');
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
    const lampOffset = number('ring_lamp_offset_deg', 'Lamp offset toward the north rim (°)', 0, -40, 40, 'any');
    const lampSwing = number('ring_lamp_swing_deg', 'Yearly lamp swing (°)', 0, 0, 40, 'any');
    section('Terrain');
    const globe = choice('ring_globe', 'Terrain source', [['', 'Generate terrain']]);
    const inclination = number('ring_inclination_deg', 'Great-circle inclination (°)', 0, 0, 180, 'any');
    const node = number('ring_node_deg', 'Ascending node longitude (°)', 0, -180, 180, 'any');
    const globeMode = choice('ring_globe_mode', 'Globe placement', [['great_circle', 'One great circle of the globe'],
      ['full_wrap', 'The whole globe, stretched onto the belt']]);
    const stretchNote = element('p');
    stretchNote.className = 'field-note';
    stretchNote.setAttribute('aria-live', 'polite');
    group.append(stretchNote);
    const phase = number('ring_globe_phase_deg', 'Seam position along the globe (°)', 0, -180, 180, 'any');
    const landMode = choice('ring_globe_land_mode', 'Coasts', [['exact', "The globe's own coasts"],
      ['adjusted', 'Sea re-levelled to the land share']]);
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
      ['braided', 'Braided ridges'], ['engineered', 'Engineered sectors']]);
    const sectors = number('ring_sectors', 'Repeats around the belt', 4, 1, 24, 1);
    const spill = choice('ring_spill_mountains', 'Spill mountains', [['no', 'None'], ['yes', 'Sediment piled against the rim walls']]);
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
    const engineering = element('output');
    engineering.className = 'ringworld-engineering';
    engineering.setAttribute('aria-live', 'polite');
    const advancedFields = [physics, radiusInput, periodInput, rpm, speed, gravity,
      brief.querySelector('[name=rotation_direction]'), flux, brief.querySelector('[name=ring_rim_sea_percent]'), transit,
      lampOffset, lampSwing,
      ...['craton_warp', 'max_orogeny_m', 'flat_wind_turn_deg'].map(key => brief.querySelector('[name=' + key + ']'))];
    // The form is assembled below; find controls through the brief until then.
    function refresh(changed) {
      if (changed === scale) {
        for (const [key, value] of Object.entries(SCALES[scale.value])) form.elements[key].value = value;
      }
      const advanced = depth.value === 'advanced';
      for (const input of advancedFields) input.parentElement.hidden = !advanced;
      const overridden = physics.value === 'override';
      const tau = 2 * Math.PI;
      radiusInput.min = overridden ? '0.000001' : String(Number(circumference.min) / tau);
      radiusInput.max = overridden ? '1000000000' : String(Number(circumference.max) / tau);
      circumference.parentElement.firstElementChild.textContent = overridden
        ? t('Mapped belt length (km)') : t('Circumference (km)');
      radiusInput.parentElement.firstElementChild.textContent = overridden
        ? t('Physical radius (km)') : t('Radius (km)');
      let radius = circumference.valueAsNumber / tau;
      if (changed === radiusInput && !overridden) {
        radius = radiusInput.valueAsNumber;
        if (radius > 0) circumference.value = String(radius * tau);
      } else if (overridden && radiusInput.value) radius = radiusInput.valueAsNumber;
      const dimensionHelp = overridden
        ? t('The mapped length and physical radius are independent in Author override. The map can show just one stretch of a larger ring.')
        : circumference.validity.rangeOverflow
          ? t('A linked ring can be at most {length} km around. Use Author override for a larger physical radius.', {
            length: Number(circumference.max).toLocaleString(),
          }) : '';
      dimensionNote.hidden = !dimensionHelp;
      if (dimensionNote.textContent !== dimensionHelp) dimensionNote.textContent = dimensionHelp;
      let hours = tau * Math.sqrt(radius * 1000 / gravity.valueAsNumber) / 3600;
      if (changed === rpm) hours = 1 / (rpm.valueAsNumber * 60);
      else if (changed === speed) hours = tau * radius / (3600 * speed.valueAsNumber);
      else if (changed === periodInput || (overridden && periodInput.value)) hours = periodInput.valueAsNumber;
      if (!overridden && [periodInput, rpm, speed].includes(changed) && hours > 0) {
        gravity.value = String(radius * 1000 * (tau / (hours * 3600)) ** 2);
      }
      for (const [input, value] of [[radiusInput, radius], [periodInput, hours],
        [rpm, 1 / (60 * hours)], [speed, tau * radius / (3600 * hours)]]) {
        if (input !== changed) input.value = !Number.isFinite(value) ? ''
          : input === radiusInput ? String(value) : String(Number(value.toPrecision(12)));
      }
      note.parentElement.hidden = !advanced || !overridden;
      if (changed === light && light.value === 'orbital' && brightness.value === '700') flux.value = '1361';
      if (changed === brightness && brightness.value !== 'custom') flux.value = brightness.value;
      if (changed !== brightness) brightness.value = ['400','700','1000','1361'].includes(flux.value) ? flux.value : 'custom';
      flux.parentElement.hidden = !advanced && brightness.value !== 'custom';
      for (const key of ['target_land_fraction', 'max_orogeny_m', 'craton_warp']) {
        const field = form.elements[key];
        // A globe's sea re-levelled to the land share still reads the share.
        field.disabled = Boolean(globe.value) && !(key === 'target_land_fraction' && landMode.value === 'adjusted');
        field.parentElement.hidden = field.disabled || (!advanced && advancedFields.includes(field));
      }
      if (changed === depth && !advanced && advancedFields.some(field => !field.checkValidity() && field.parentElement.hidden)) {
        depth.value = 'advanced';
        refresh();
        return;
      }
      const field = air.value === 'field';
      for (const control of [rim, spill]) {
        control.disabled = field;
        control.parentElement.hidden = field;
      }
      const natural = light.value === 'orbital';
      for (const input of [form.elements.ring_daylight, form.elements.day_length_hours]) {
        input.disabled = natural;
        input.parentElement.hidden = natural;
      }
      // Only a central lamp has a place on the spin axis to move along.
      for (const input of [lampOffset, lampSwing]) {
        input.disabled = light.value !== 'central';
        input.parentElement.hidden = input.disabled || !advanced;
      }
      const wrapped = globeMode.value === 'full_wrap';
      for (const input of [globeMode, phase, landMode]) {
        input.disabled = !globe.value;
        input.parentElement.hidden = input.disabled;
      }
      for (const input of [inclination, node]) {
        input.disabled = !globe.value || wrapped;
        input.parentElement.hidden = input.disabled;
      }
      // The whole globe is an equirectangular map laid on the belt: its
      // equator is twice a meridian, the belt circumference / width times.
      const squeeze = circumference.valueAsNumber / (2 * width.valueAsNumber);
      stretchNote.hidden = !globe.value || !wrapped || !Number.isFinite(squeeze);
      stretchNote.textContent = stretchNote.hidden ? '' : squeeze > 1.01
        ? t('Stretched to fit: the globe’s poles run along the rims and its lands are squeezed {factor}× north to south.', {
          factor: squeeze.toLocaleString(undefined, {maximumFractionDigits: 1}),
        }) : t('Stretched to fit: the globe’s poles run along the rims.');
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
      const cells = DETAIL_CELLS[form.elements.detail?.value] || DETAIL_CELLS.sketch;
      const cell = Math.sqrt(circumference.valueAsNumber * width.valueAsNumber / cells);
      scaleNote.textContent = cell < 1 ? t('Each map cell spans about {cell} m at this detail.', {cell: format(cell * 1000)})
        : t('Each map cell spans about {cell} km at this detail.', {cell: format(cell)});
      if (scale.value === 'habitat' && !field) {
        scaleNote.textContent += ' ' + t('The map is the whole inner floor of a cylinder lit through its sky windows. Its mountains are landscaped hills and its weather one air mass; end walls as tall as the radius close it and hold all its air.');
      } else if (scale.value === 'huge') {
        scaleNote.textContent += ' ' + t('This is the most floor the map holds. Coasts, valleys and towns finer than a cell are averaged, the weather is solved on a coarser grid and one lighting cycle serves the whole belt. A ring round a star is far larger: treat this map as one stretch of it and set its radius under Author override.');
      }
      const habitat = habitatPhysics({radius_km: radius, gravity: gravity.valueAsNumber, rim_m: field ? 0 : rim.valueAsNumber,
        speed_kms: tau * radius / (3600 * hours)});
      const percent = value => (value * 100).toLocaleString(undefined, {maximumFractionDigits: 2});
      const lines = [field ? t('A transparent field holds the air at both edges: walk to the rim and look out into space.')
        : t('Air held by the rim walls: {share}% at {temperature}', {share: percent(habitat.air_retained), temperature: window.AtlasUnits.format('temperature-c', 15)})];
      if (!field && habitat.air_warning) {
        lines.push(t('The rim walls are too low to hold the air: {lost}% spills over the rims. Raise them to about {needed} m.', {
          lost: percent(1 - habitat.air_retained),
          needed: (Math.ceil(habitat.scale_height_km * Math.log(100) / 5) * 5000).toLocaleString(),
        }));
      }
      lines.push(t('Floor material needed: {strength} MJ/kg ({material})', {
        strength: format(habitat.hoop_specific_strength_jkg / 1e6), material: t(MATERIAL_WORDS[habitat.material]),
      }));
      if (light.value === 'central') lines.push(t('A ring round its own sun drifts off-centre without station-keeping thrusters.'));
      if (overridden) lines.push(t('Gravity is the author’s, not the spin’s alone; these readings use it.'));
      engineering.textContent = Number.isFinite(habitat.hoop_specific_strength_jkg) ? lines.join(' · ') : '';
      engineering.dataset.warning = !field && habitat.air_warning ? 'air' : '';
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
    dialog.append(header, description, reading, engineering, form);
    document.body.append(dialog);

    function payload() {
      const {name, seed, detail, custom_daylight, recipe, scale: _scale, count, controls, brightness, physics, radius, period, rpm, speed, ...settings} = Object.fromEntries(new FormData(form));
      if (physics === 'override') {
        settings.ring_spin_hours = Number(period);
        settings.ring_radius_km = Number(radius);
      } else settings.ring_physics_note = '';
      if (settings.ring_daylight === 'custom') settings.ring_daylight = custom_daylight;
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages' || key === 'ring_spill_mountains') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'rotation_direction', 'ring_landform', 'ring_globe', 'ring_light_source', 'ring_physics_note', 'ring_air_holder',
          'ring_globe_mode', 'ring_globe_land_mode'].includes(key)) {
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
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg', 'ring_transit_kmh',
        'ring_lamp_offset_deg', 'ring_lamp_swing_deg'].includes(event.target.name)) return;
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
      values.ring_spill_mountains = values.ring_spill_mountains ? 'yes' : 'no';
      const floor = Number(values.flat_width_km) || 12000;
      values.scale = floor < 500 ? 'habitat' : floor >= 30000 ? 'huge' : 'ring';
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
  window.AtlasRingworldCreate = Object.freeze({open, physics: habitatPhysics});
})();

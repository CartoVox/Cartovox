/* The ringworld workshop, in steps: Size & air, Light, Terrain, Candidates
   (web/planar-workshop.js) and Build, beside the ring itself
   (web/ringworld-stage.js). The ring's dimensions are the length and width
   of its unrolled inner floor. */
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
  /* The floor's light averaged over day, night, the year and rim to rim,
     and the line under which the belt has no warm state: world/ringworld.py
     floor_sunlight_wm2 and snowball_floor_wm2 (OLR_A / (1 - ALBEDO) with no
     greenhouse), DEFAULT_ORBIT_WM2 and NEAR_SNOWBALL_SHARE. A belt is one
     temperature rim to rim, so it freezes all at once below that line. */
  const ORBITAL_GAIN = Math.cos(Math.PI / 4) / Math.PI;
  const DEFAULT_ORBIT_WM2 = 1512;
  const SNOWBALL_FLOOR_WM2 = 203.3 / (1 - 0.3);
  const NEAR_SNOWBALL_SHARE = 0.1;
  function floorSunlight({light, flux, daylight, radius_km, width_km, lamp}) {
    if (light === 'orbital') return flux * ORBITAL_GAIN;
    if (light === 'distributed') return flux * daylight;
    const half = width_km / 2;
    const across = north => {
      const low = (-half - north) / radius_km;
      const high = (half - north) / radius_km;
      return radius_km / width_km * (high / Math.hypot(1, high) - low / Math.hypot(1, low));
    };
    const norths = lamp && (lamp.offset_deg || lamp.swing_deg)
      ? Array.from({length: 12}, (_, month) => radius_km * Math.tan(Math.PI / 180
        * (lamp.offset_deg + lamp.swing_deg * Math.sin(2 * Math.PI * (month + 0.5) / 12))))
      : [0];
    return flux * daylight * norths.reduce((sum, north) => sum + across(north), 0) / norths.length;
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

  /* The workshop's steps, in order, each with its lead. Every control lives
     on one step, but the form is still one form: each field reaches the
     server under the name it always had, so saved recipes, Advanced and the
     API read the same keys. */
  const STEPS = [
    ['size', 'Size & air', ['The inner belt wraps from east to west. Its two rims bound the map.',
      'Set how big the ring is, how it spins and what holds its air.']],
    ['light', 'Light', ['Choose what lights the floor, how bright it is, and how day and night pass over it.']],
    ['terrain', 'Terrain', ['Let the workshop raise the land, or draw the belt from one of your saved globes.']],
    ['candidates', 'Candidates', ['Search seeds to compare belts made from these settings, or go on to Build without choosing one.']],
    ['build', 'Build', ['Name the ring, choose who lives on it, and build it.']],
  ];
  const distance = km => {
    const format = value => value.toLocaleString(undefined, {maximumSignificantDigits: 4});
    return km < 1 ? t('{m} m', {m: format(km * 1000)}) : t('{km} km', {km: format(km)});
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
    const stages = window.AtlasRingworldStage;
    const dialog = element('dialog');
    dialog.id = dialogId;
    dialog.className = 'flat-world-dialog ringworld-workshop ring-steps';
    dialog.setAttribute('aria-labelledby', dialogId + '-title');
    const heading = element('h2', 'Ringworld workshop');
    heading.id = dialogId + '-title';
    // The step bar: every step can be opened at any time, and nothing typed
    // on one is lost by going to another.
    const bar = element('nav');
    bar.className = 'ring-steps-bar';
    bar.setAttribute('aria-label', t('Ringworld steps'));
    const stepList = element('ol');
    const stepItems = {};
    STEPS.forEach(([id, title], index) => {
      const item = element('li');
      item.dataset.ringStep = id;
      const go = element('button');
      go.type = 'button';
      go.className = 'ring-step';
      const number = element('span');
      number.className = 'ring-step-num';
      number.textContent = String(index + 1);
      const name = element('span', title);
      name.className = 'ring-step-name';
      go.append(number, name);
      go.addEventListener('click', () => goTo(id));
      item.append(go);
      stepList.append(item);
      stepItems[id] = item;
    });
    bar.append(stepList);
    const form = element('form');
    form.className = 'ring-steps-form';
    const main = element('div');
    main.className = 'ring-steps-main';
    const intro = element('div');
    intro.className = 'ring-steps-intro';
    const stepCount = element('p');
    stepCount.className = 'ring-steps-count';
    const stepTitle = element('h3');
    stepTitle.tabIndex = -1;
    const stepLead = element('p');
    stepLead.className = 'ring-steps-lead';
    intro.append(stepCount, stepTitle, stepLead);
    const brief = element('div');
    brief.className = 'ringworld-brief';
    const results = element('section');
    results.className = 'ringworld-results';
    results.dataset.step = 'candidates';
    main.append(intro, brief, results);
    // The ring itself, beside every step: the 3D band (or the section
    // alone) and the engineering readings.
    const stageHost = element('aside');
    stageHost.className = 'ring-stage';
    stageHost.setAttribute('aria-label', t('The ring'));
    let group;
    function section(title, step) {
      group = element('fieldset');
      group.dataset.step = step;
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
      const precision = step === 'any' ? globalThis.AtlasFormatting?.decimalStep(value, min) ?? step : step;
      Object.assign(input, {type: 'number', value, min, max, step: precision, required: value !== ''});
      return field(name, title, input);
    }
    function choice(name, title, rows) {
      const select = element('select');
      for (const [value, label] of rows) select.add(new Option(t(label), value));
      return field(name, title, select);
    }
    function note(live = 'polite') {
      const node = element('p');
      node.className = 'field-note';
      if (live === 'status') node.setAttribute('role', 'status');
      else node.setAttribute('aria-live', live);
      group.append(node);
      return node;
    }

    // Simple or Advanced holds for every step.
    group = element('div');
    group.className = 'ring-depth';
    group.dataset.step = 'size light terrain';
    brief.append(group);
    const depth = choice('controls', 'Settings', [['simple', 'Simple'], ['advanced', 'Advanced']]);

    /* 1 · Size & air */
    section('Habitat', 'size');
    const scale = choice('scale', 'Habitat scale', [['ring', 'Mid-sized ring'], ['habitat', 'Small habitat cylinder'],
      ['huge', 'Huge ring']]);
    const recipes = {
      garden: {ring_landform: 'continental', target_land_fraction: .35, ring_daylight: '0.5',
        ring_screens: 1, stellar_irradiance_wm2: 825},
      ocean: {ring_landform: 'archipelago', target_land_fraction: .18, ring_daylight: '0.5',
        ring_screens: 2, stellar_irradiance_wm2: 760},
      highland: {ring_landform: 'spine', target_land_fraction: .64, ring_daylight: '0.75',
        ring_screens: 3, stellar_irradiance_wm2: 520},
      twilight: {ring_landform: 'strait', target_land_fraction: .45, ring_daylight: '0.25',
        ring_screens: 8, stellar_irradiance_wm2: 1650},
      braided: {ring_landform: 'braided', target_land_fraction: .42, ring_daylight: '0.5',
        ring_screens: 4, stellar_irradiance_wm2: 780},
    };
    const recipe = choice('recipe', 'Habitat preset', [['garden', 'Garden belt'], ['ocean', 'Ocean belt'],
      ['highland', 'Highland belt'], ['twilight', 'Twilight belt'], ['braided', 'Braided belt'], ['custom', 'Custom']]);
    const circumference = number('flat_width_km', 'Circumference (km)', 12000, 5, 40000, 'any');
    const width = number('flat_height_km', 'Belt width (km)', 2000, 5, 20000, 'any');
    const scaleNote = note();
    const dimensionNote = note('status');
    dimensionNote.hidden = true;
    section('Spin', 'size');
    const gravity = number('gravity', 'Surface gravity (m/s²)', 9.80665, 0.5, 40, 'any');
    const physics = choice('physics', 'Habitat physics', [['linked', 'Linked dimensions and spin'], ['override', 'Author override']]);
    const radiusInput = number('radius', 'Radius (km)', '', 0.000001, 1e9, 'any');
    const periodInput = number('period', 'Spin period (hours)', '', 0.000001, 1e9, 'any');
    const rpm = number('rpm', 'Revolutions per minute', '', 0.00000000001, 1e7, 'any');
    const speed = number('speed', 'Rim speed (km/s)', '', 0.00000000001, 1e12, 'any');
    for (const input of [radiusInput, periodInput, rpm, speed]) input.required = true;
    const lore = field('ring_physics_note', 'Lore explanation (optional)', element('input'));
    lore.maxLength = 500;
    choice('rotation_direction', 'Spin direction', [['prograde', 'Prograde'], ['retrograde', 'Retrograde']]);
    section('Air and rims', 'size');
    const air = choice('ring_air_holder', 'Air held by', [['walls', 'Rim walls'], ['field', 'A transparent field']]);
    const rim = number('ring_rim_height_m', 'Rim height (m)', 50000, 0, 2000000, 'any');
    number('ring_rim_sea_percent', 'Sea inside each rim (% of belt width)', 2, 0, 8, 'any');
    const transit = number('ring_transit_kmh', 'Rim transit speed (km/h)', 600, 0, 20000, 'any');

    /* 2 · Light */
    section('Light source', 'light');
    group.classList.add('ring-wide');
    const light = choice('ring_light_source', 'Light source', [['central', 'Central lamp'], ['orbital', 'Orbiting a star'], ['distributed', 'Local lighting infrastructure']]);
    const brightness = choice('brightness', 'Light intensity', [['custom', 'Custom'], ['400', 'Arctic summer light · 400 W/m²'],
      ['825', 'Bright afternoon · 825 W/m²'], ['1000', 'Sahara noon · 1,000 W/m²'], ['1361', 'Earth orbit · 1,361 W/m²'],
      [String(DEFAULT_ORBIT_WM2), 'Orbit at 0.95 AU · 1,512 W/m²']]);
    const flux = number('stellar_irradiance_wm2', 'Incident light (W/m²)', 825, 50, 6000, 'any');
    const lightNote = note();
    section('Day and night', 'light');
    choice('ring_daylight', 'Lighting', [
      ['0.5', 'Equal day and night'], ['0.25', 'Long nights'], ['0.75', 'Long days'],
      ['1', 'Continuous daylight'], ['custom', 'Custom'],
    ]);
    const screens = number('ring_screens', 'Shadow screens', 1, 1, 32, 1);
    const fraction = number('custom_daylight', 'Daylight fraction', 0.5, 0.1, 1, 'any');
    number('day_length_hours', 'Lighting cycle (hours)', 24, 1, 2000, 'any');
    section('The lamp on the axis', 'light');
    const lampOffset = number('ring_lamp_offset_deg', 'Lamp offset toward the north rim (°)', 0, -40, 40, 'any');
    const lampSwing = number('ring_lamp_swing_deg', 'Yearly lamp swing (°)', 0, 0, 40, 'any');

    /* 3 · Terrain */
    section('Terrain source', 'terrain');
    group.classList.add('ring-source');
    const globe = choice('ring_globe', 'Terrain source', [['', 'Generate terrain']]);
    const globeMode = choice('ring_globe_mode', 'Globe placement', [['great_circle', 'One great circle of the globe'],
      ['full_wrap', 'The whole globe, stretched onto the belt']]);
    const pickerHost = element('div');
    pickerHost.className = 'ring-picker';
    group.append(pickerHost);
    const inclination = number('ring_inclination_deg', 'Great-circle inclination (°)', 0, 0, 180, 'any');
    const node = number('ring_node_deg', 'Ascending node longitude (°)', 0, -180, 180, 'any');
    const phase = number('ring_globe_phase_deg', 'Seam position along the globe (°)', 0, -180, 180, 'any');
    const landMode = choice('ring_globe_land_mode', 'Coasts', [['exact', "The globe's own coasts"],
      ['adjusted', 'Sea re-levelled to the land share']]);
    const stretchNote = note();
    // A picked line is typed into the same fields, as if the author had.
    const typed = (input, value) => {
      input.value = String(value);
      input.dispatchEvent(new Event('input', {bubbles: true}));
    };
    const picker = stages?.createPicker(pickerHost, {
      onCircle: circle => {
        inclination.value = String(circle.inclination_deg);
        typed(node, circle.node_deg);
      },
      onSeam: lon => typed(phase, stages.seamPhase(lon)),
    });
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
    section('Pattern', 'terrain');
    const landform = choice('ring_landform', 'Terrain pattern', [['continental', 'Continental belt'],
      ['archipelago', 'Island chains'], ['spine', 'Continental spine'], ['strait', 'Central strait'],
      ['braided', 'Braided ridges'], ['engineered', 'Engineered sectors']]);
    const sectors = number('ring_sectors', 'Repeats around the belt', 4, 1, 24, 1);
    const strength = number('ring_pattern_strength', 'Pattern strength (0–1)', .75, 0, 1, 'any');
    const spill = choice('ring_spill_mountains', 'Spill mountains', [['no', 'None'], ['yes', 'Sediment piled against the rim walls']]);
    section('Land and sea', 'terrain');
    number('target_land_fraction', 'Land share', 0.35, 0.05, 0.9, 'any');
    number('craton_warp', 'Coastline distortion (0–0.5)', .115, 0, .5, 'any');
    number('max_orogeny_m', 'Mountain uplift (m)', 6100, 500, 12000, 'any');
    number('flat_wind_turn_deg', 'Wind deflection (°)', 0, -85, 85, 'any');

    /* 4 · Candidates: what the search draws, and the search itself. */
    section('Search', 'candidates');
    group.classList.add('ring-wide');
    choice('detail', 'Detail', [['sketch', 'Sketch'], ['quick', 'Quick'], ['full', 'Full']]);
    number('seed', 'Seed', '', 0, 2147483647, 1);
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
    const summary = element('section');
    summary.className = 'ring-summary';
    summary.dataset.step = 'build';
    summary.setAttribute('aria-labelledby', dialogId + '-summary');
    const summaryTitle = element('h4', 'Your ring');
    summaryTitle.id = dialogId + '-summary';
    const summaryList = element('dl');
    summary.append(summaryTitle, summaryList);
    brief.append(summary);

    const reading = element('output');
    reading.className = 'ring-stage-reading';
    reading.setAttribute('aria-live', 'polite');
    const engineering = element('output');
    engineering.className = 'ringworld-engineering';
    engineering.setAttribute('aria-live', 'polite');
    const stage = stages?.createStage(stageHost);
    stageHost.append(reading, engineering);
    const advancedFields = [physics, radiusInput, periodInput, rpm, speed, gravity,
      brief.querySelector('[name=rotation_direction]'), flux, brief.querySelector('[name=ring_rim_sea_percent]'), transit,
      lampOffset, lampSwing,
      ...['craton_warp', 'max_orogeny_m', 'flat_wind_turn_deg'].map(key => brief.querySelector('[name=' + key + ']'))];
    function refresh(changed) {
      if (changed === scale) {
        for (const [key, value] of Object.entries(SCALES[scale.value])) {
          const field = form.elements[key];
          field.value = value;
          if (field.type === 'number') field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
        }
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
        if (radius > 0) {
          circumference.value = String(radius * tau);
          circumference.step = globalThis.AtlasFormatting?.decimalStep(circumference.value, circumference.min) ?? 'any';
        }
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
      lore.parentElement.hidden = !advanced || !overridden;
      // A ring round a star sits where its floor gets Earth's light
      // (world/ringworld.py DEFAULT_ORBIT_WM2); at Earth's own distance it
      // is a few per cent from freezing over. A lamp a preset set is no
      // star's light either; a value the author typed stays.
      const orbit = String(DEFAULT_ORBIT_WM2);
      const lampPreset = ['825', ...Object.values(recipes).map(lamp => String(lamp.stellar_irradiance_wm2))];
      if (changed === light && light.value === 'orbital' && lampPreset.includes(flux.value)) flux.value = orbit;
      else if (changed === light && light.value !== 'orbital' && brightness.value === orbit) flux.value = '825';
      if (changed === brightness && brightness.value !== 'custom') flux.value = brightness.value;
      if (changed !== brightness) brightness.value = ['400', '825', '1000', '1361', orbit].includes(flux.value) ? flux.value : 'custom';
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
      pickerHost.hidden = !globe.value || !picker;
      // Disabled fields are not sent, so the wrapped globe's node is nought.
      picker?.update({globe: globe.value, mode: globeMode.value, inclination: inclination.valueAsNumber,
        node: wrapped ? 0 : node.valueAsNumber, phase: phase.valueAsNumber});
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
      // The band and the section show what these numbers say, to scale.
      const daylight = form.elements.ring_daylight.value === 'custom' ? fraction.valueAsNumber
        : Number(form.elements.ring_daylight.value);
      const lamp = light.value === 'central' ? {offset_deg: lampOffset.valueAsNumber || 0, swing_deg: lampSwing.valueAsNumber || 0} : null;
      const floorLight = floorSunlight({light: light.value, flux: flux.valueAsNumber, daylight, radius_km: radius,
        width_km: width.valueAsNumber, lamp});
      const lightWords = {floor: Math.round(floorLight).toLocaleString(), line: Math.round(SNOWBALL_FLOOR_WM2).toLocaleString(),
        percent: Math.max(1, Math.round((floorLight / SNOWBALL_FLOOR_WM2 - 1) * 100)).toLocaleString()};
      const frozen = floorLight < SNOWBALL_FLOOR_WM2;
      const near = !frozen && floorLight < SNOWBALL_FLOOR_WM2 * (1 + NEAR_SNOWBALL_SHARE);
      lightNote.textContent = !Number.isFinite(floorLight) || floorLight <= 0 ? ''
        : frozen ? t('The floor gets {floor} W/m² of light, averaged over day and night: under the {line} W/m² a belt needs to stay above freezing, so this ring freezes over.', lightWords)
          : near ? t('The floor gets {floor} W/m² of light, averaged over day and night: only {percent}% above the {line} W/m² under which the whole belt freezes over at once.', lightWords)
            : t('The floor gets {floor} W/m² of light, averaged over day and night; Earth averages 340.', lightWords);
      lightNote.dataset.warning = frozen ? 'frozen' : near ? 'near' : '';
      const shown = [width.valueAsNumber, radius, rim.valueAsNumber, habitat.scale_height_km];
      if (stage && shown.every(value => Number.isFinite(value) && value >= 0) && radius > 0 && width.valueAsNumber > 0) {
        stage.update({width_km: width.valueAsNumber, radius_km: radius, rim_km: rim.valueAsNumber / 1000, field,
          air_km: habitat.scale_height_km, sea_share: (Number(form.elements.ring_rim_sea_percent.value) || 0) / 100,
          light: light.value, screens: screens.valueAsNumber || 1, daylight: Number.isFinite(daylight) ? daylight : 0.5,
          lamp});
      }
      // A fieldset whose every field is put away goes with them.
      for (const set of brief.querySelectorAll('fieldset')) {
        set.toggleAttribute('data-empty', ![...set.children].some(child => child.tagName !== 'LEGEND' && !child.hidden));
      }
      summarise();
    }

    /* Build's summary: each earlier step in a line, with the way back to it. */
    let chosen = null;
    const chosenSeed = () => chosen ? t('Selected seed {seed}', {seed: chosen.seed})
      : form.elements.seed.value ? t('Seed {seed}', {seed: form.elements.seed.value}) : t('A new random seed');
    function summarise() {
      const said = control => control.selectedOptions?.[0]?.textContent || control.value;
      const rows = {
        size: [said(scale), t('{length} round, {width} across', {length: distance(circumference.valueAsNumber || 0),
          width: distance(width.valueAsNumber || 0)}), said(air)],
        light: [said(light), t('{flux} W/m²', {flux: Number(flux.value).toLocaleString()}),
          ...(light.value === 'orbital' ? [] : [said(form.elements.ring_daylight)])],
        terrain: globe.value ? [said(globe), said(globeMode), said(landMode)]
          : [said(landform), t('Land share {share}%', {share: Math.round(Number(form.elements.target_land_fraction.value) * 100)})],
        candidates: [chosenSeed()],
      };
      summaryList.replaceChildren();
      for (const [id, title] of STEPS) {
        if (!rows[id]) continue;
        const term = element('dt', title);
        const words = element('dd');
        const text = element('span');
        text.textContent = rows[id].filter(Boolean).join(' · ');
        const change = button('Change', () => goTo(id));
        change.setAttribute('aria-label', t('Change {step}', {step: t(title)}));
        words.append(text, change);
        summaryList.append(term, words);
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
    header.append(heading, bar, close);
    const submit = element('button', 'Build ringworld');
    submit.type = 'submit';
    submit.className = 'btn btn-primary';
    const back = button('Back', () => goTo(STEPS[stepIndex() - 1][0]));
    back.classList.add('ring-steps-back');
    const forward = element('button');
    forward.type = 'button';
    forward.className = 'btn btn-primary';
    forward.addEventListener('click', advance);
    const footer = element('div');
    footer.className = 'ringworld-footer';
    footer.append(back, forward, submit);
    form.append(main, stageHost, footer);
    dialog.append(header, form);
    document.body.append(dialog);

    let step = 'size';
    const stepIndex = () => STEPS.findIndex(([id]) => id === step);
    function goTo(id, {focus = true} = {}) {
      step = id;
      form.dataset.step = id;
      for (const holder of form.querySelectorAll('[data-step]')) {
        holder.toggleAttribute('data-off', !holder.dataset.step.split(' ').includes(id));
      }
      const index = stepIndex();
      const [, title, lead] = STEPS[index];
      STEPS.forEach(([other], position) => {
        const item = stepItems[other];
        item.dataset.stepState = position < index ? 'done' : position === index ? 'current' : 'next';
        if (position === index) item.firstElementChild.setAttribute('aria-current', 'step');
        else item.firstElementChild.removeAttribute('aria-current');
      });
      stepCount.textContent = t('Step {number} of {count}', {number: index + 1, count: STEPS.length});
      stepTitle.textContent = t(title);
      stepLead.textContent = lead.map(sentence => t(sentence)).join(' ');
      back.hidden = index === 0;
      forward.hidden = id === 'build';
      submit.hidden = id !== 'build';
      if (!forward.hidden) forward.textContent = t('Next: {step} →', {step: t(STEPS[index + 1][1])});
      const chosen = footer.querySelector('output');
      if (chosen) chosen.hidden = id !== 'candidates' && id !== 'build';
      summarise();
      main.scrollTop = 0;
      if (focus) stepTitle.focus({preventScroll: true});
    }

    /* Next checks this step's own fields first. A field Simple puts away is
       brought back by Advanced so its problem can be shown. */
    function reveal(control) {
      const holder = control.closest('[data-step]');
      const home = holder?.dataset.step.split(' ') || [];
      if (home.length && !home.includes(step)) goTo(home[0], {focus: false});
      if (control.closest('label')?.hidden && depth.value !== 'advanced') {
        depth.value = 'advanced';
        refresh();
      }
    }
    function advance() {
      const own = [...brief.querySelectorAll(`[data-step="${step}"] [name]`)].filter(control => !control.disabled);
      const invalid = own.find(control => !control.checkValidity());
      if (invalid) {
        reveal(invalid);
        invalid.reportValidity();
        return;
      }
      goTo(STEPS[stepIndex() + 1][0]);
    }
    // Finding candidates or building checks every step; the first problem
    // opens the step it is on.
    let revealing = false;
    form.addEventListener('invalid', event => {
      if (revealing) return;
      revealing = true;
      queueMicrotask(() => { revealing = false; });
      reveal(event.target);
    }, true);
    // Return in a setting moves on a step (in a search filter it does
    // nothing); only Build's builds.
    form.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || step === 'build' || !event.target.matches('input')) return;
      event.preventDefault();
      if (brief.contains(event.target)) advance();
    });
    form.addEventListener('submit', event => {
      if (step === 'build') return;
      event.preventDefault();
      event.stopImmediatePropagation();
      advance();
    });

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
    status.className = 'ring-steps-status';
    const workshop = window.AtlasPlanarWorkshop.attach({ring: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload, onRender: ({selected, candidates}) => {
        // The band wears the chosen candidate, or the first one found.
        chosen = selected;
        stage?.setPicture((selected || candidates[0])?.image || null);
        summarise();
      }});
    // What is chosen, search progress and build errors show on every step,
    // between Back and the way on.
    const says = element('div');
    says.className = 'ring-steps-says';
    says.append(footer.querySelector('output'), status);
    footer.insertBefore(says, forward);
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
        const field = form.elements[key];
        if (!field || value == null) continue;
        field.value = value;
        if (field.type === 'number' && field.step !== '1') {
          field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
        }
      }
    }
    goTo('size', {focus: false});
    refresh();
    dialog.showModal();
    dialog.addEventListener('refresh-globes', listGlobes);
    listGlobes();
  }
  window.AtlasRingworldCreate = Object.freeze({open, physics: habitatPhysics});
})();

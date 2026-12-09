/* The ringworld workshop, in steps: Size & air, Light, Terrain, Candidates
   (web/planar-workshop.js) and Build, beside the ring itself
   (web/ringworld-stage.js). The steps are walked by web/planar-steps.js,
   as the flat world's and the doughnut's are. The ring's dimensions are
   the length and width of its unrolled inner floor. */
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
  function habitatPhysics({radius_km, gravity, rim_m, speed_kms, air_holder, temperature_k = NOMINAL_SURFACE_K}) {
    const radius = radius_km * 1000;
    const rst = GAS_CONSTANT * temperature_k / AIR_MOLAR_KG;
    let held = 0;
    const closed = air_holder === 'dome' || rim_m >= radius;
    if (closed || air_holder === 'field') held = 1;
    else if (rim_m > 0) {
      const potential = gravity * (rim_m - rim_m * rim_m / (2 * radius));
      held = -Math.expm1(-potential / rst) / -Math.expm1(-gravity * radius / (2 * rst));
    }
    const need = (speed_kms * 1000) ** 2;
    return {
      air_retained: held, air_warning: held < AIR_HELD_WARNING, closed_ends: closed,
      scale_height_km: rst / gravity / 1000, hoop_specific_strength_jkg: need,
      material: (MATERIALS.find(([, strength]) => strength >= need) || ['beyond'])[0],
    };
  }
  /* The floor's light averaged over day, night, the year and rim to rim,
     and the line under which the belt has no warm state: world/ringworld.py
     floor_sunlight_wm2 and snowball_floor_wm2, DEFAULT_ORBIT_WM2 and
     NEAR_SNOWBALL_SHARE. A belt is one
     temperature rim to rim, so it freezes all at once below that line. */
  const ORBITAL_GAIN = Math.cos(Math.PI / 4) / Math.PI;
  const DEFAULT_ORBIT_WM2 = 1512;
  const snowballFloor = greenhouse => (203.3 - 2.09 * greenhouse) / (1 - 0.3);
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
  const AU_KM = 149597870.7;
  const DEFAULT_TRENCH_M = -8900;
  const DEFAULT_CATCHMENT_KM2 = 9000;
  const largestSheet = {flat_width_km: 40000, flat_height_km: 8000, gravity: 9.80665, ring_rim_height_m: 50000,
    ring_light_source: 'central', max_orogeny_m: 9000, ring_transit_kmh: 3000, ring_rim_sea_percent: 2};
  /* The 1 AU example uses the largest mapped stretch and its own radius. */
  const SCALES = {
    habitat: {flat_width_km: 25.1327412, flat_height_km: 12, gravity: 9.80665, ring_rim_height_m: 4000,
      ring_light_source: 'distributed', max_orogeny_m: 500, ring_transit_kmh: 120, ring_rim_sea_percent: 2},
    ring: {flat_width_km: 12000, flat_height_km: 2000, gravity: 9.80665, ring_rim_height_m: 50000,
      ring_light_source: 'central', max_orogeny_m: 6100, ring_transit_kmh: 600, ring_rim_sea_percent: 2},
    huge: largestSheet,
    au: largestSheet,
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
    const format = value => figure(value, {maximumSignificantDigits: 4});
    return km < 1 ? t('{m} m', {m: format(km * 1000)}) : t('{km} km', {km: format(km)});
  };

  // One still relief image in every graphics mode. Coalesce picker edits while
  // the server is drawing and publish only the most recent placement.
  function globeStrip(host) {
    const figure = element('figure');
    figure.className = 'ring-globe-strip';
    const image = element('img');
    image.alt = t('Relief of the selected globe belt');
    image.hidden = true;
    const caption = element('figcaption', 'Selected globe belt');
    figure.append(caption, image);
    host.append(figure);
    let wanted = '', timer, busy = false;
    async function draw() {
      if (busy || !wanted) return;
      const body = wanted;
      busy = true;
      try {
        const response = await fetch('/api/ringworld/candidate', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body,
        });
        const result = await response.json();
        if (body !== wanted) return;
        if (!response.ok) {
          caption.textContent = window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
            || result.error || t('The candidates could not be drawn.');
        } else {
          image.src = result.image;
          image.hidden = false;
          caption.textContent = t('Selected globe belt');
        }
      } catch {
        if (body === wanted) caption.textContent = t('The candidates could not be drawn.');
      } finally {
        busy = false;
        if (wanted && body !== wanted) {
          clearTimeout(timer);
          timer = setTimeout(draw, 150);
        }
      }
    }
    return body => {
      const next = body ? JSON.stringify(body) : '';
      if (wanted === next) return;
      wanted = next;
      clearTimeout(timer);
      image.hidden = true;
      if (wanted) {
        caption.textContent = t('Drawing the selected belt…');
        timer = setTimeout(draw, 150);
      }
    };
  }

  function open(source = null) {
    const dialogId = source?.edit ? 'ringworld-edit-dialog' : source ? 'ringworld-variant-dialog' : 'ringworld-dialog';
    const existing = document.getElementById(dialogId);
    if (existing) {
      if (!existing.open) {
        existing.showModal();
        existing.dispatchEvent(new Event('refresh-globes'));
      }
      return;
    }
    const stages = window.AtlasRingworldStage;
    const units = window.AtlasUnits;
    const saved = source?.settings || {};
    const spin = {radius: saved.ring_radius_km || 0, period: saved.ring_spin_hours || 0};
    const dialog = element('dialog');
    dialog.id = dialogId;
    dialog.className = 'flat-world-dialog ringworld-workshop ring-steps';
    dialog.setAttribute('aria-labelledby', dialogId + '-title');
    const heading = element('h2', 'Ringworld workshop');
    heading.id = dialogId + '-title';
    const form = element('form');
    form.className = 'ring-steps-form';
    const main = element('div');
    main.className = 'ring-steps-main';
    const brief = element('div');
    brief.className = 'ringworld-brief';
    const results = element('section');
    results.className = 'ringworld-results';
    results.dataset.step = 'candidates';
    main.append(brief, results);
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
      ['huge', 'Huge ring'], ['au', '1 AU ring'], ['custom', 'Custom']]);
    let currentScale = scale.value;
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
    const air = choice('ring_air_holder', 'Air held by', [['walls', 'Rim walls'], ['field', 'A transparent field'],
      ['terraces', 'Terraced walls'], ['dome', 'Roofed dome']]);
    const wear = choice('ring_wall_wear', 'Wall wear by age', [['none', 'None'],
      ['weathered', 'Weathered (10% lower)'], ['ancient', 'Ancient (30% lower)']]);
    const rim = number('ring_rim_height_m', 'Rim height (m)', 50000, 0, 2000000, 'any');
    const keel = number('ring_keel_thickness_km', 'Keel thickness (km)', 0, 0, 2000, 'any');
    keel.step = 'any';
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
    const greenhouse = number('atmospheric_greenhouse_c', '', 0, -80, 120, 'any');
    greenhouse.parentElement.firstElementChild.textContent = t('Greenhouse temperature offset ({unit})', {
      unit: units.unit('temperature-delta-c', 'metric'),
    });
    greenhouse.step = 'any';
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
    const biomeSource = choice('ring_globe_biomes', 'Land biomes', [['no', 'Ring climate'], ['yes', 'From the source globe']]);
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
      onSeam: value => typed(phase, value),
    });
    const setStrip = globeStrip(pickerHost);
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
    const edge = choice('ring_edge_treatment', 'Rim shoreline', [['natural', 'Natural coast'],
      ['shelves', 'Shallow shelves'], ['spillways', 'Spillways']]);
    number('target_land_fraction', 'Land share', 0.35, 0.05, 0.9, 'any');
    number('craton_warp', 'Coastline distortion (0–0.5)', .115, 0, .5, 'any');
    number('max_orogeny_m', 'Mountain uplift (m)', 6100, 500, 12000, 'any');
    const trench = number('trench_depth_m', 'Ocean trench relief (m)', -DEFAULT_TRENCH_M, 4200, 30000, 'any');
    trench.step = 'any';
    let catchmentKm2 = saved.river_threshold_km2 ?? DEFAULT_CATCHMENT_KM2;
    let catchmentSystem;
    const catchment = number('river_threshold_km2', 'River catchment size ({unit})',
      DEFAULT_CATCHMENT_KM2, 1, 1e7, 'any');
    catchment.step = 'any';

    function showCatchmentUnits() {
      catchmentSystem = units.current();
      const area = km2 => units.convert('area-km2', km2, catchmentSystem);
      Object.assign(catchment, {min: area(1), max: area(1e7), value: area(catchmentKm2) ?? ''});
      catchment.parentElement.firstElementChild.textContent = t('River catchment size ({unit})', {
        unit: t(units.areaSymbol(catchmentSystem)),
      });
    }
    const unitObserver = new MutationObserver(() => {
      showCatchmentUnits();
      refresh();
    });
    dialog.addEventListener('close', () => unitObserver.disconnect());

    number('flat_wind_turn_deg', 'Wind deflection (°)', 0, -90, 90, 'any');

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

    const reading = element('output');
    reading.className = 'ring-stage-reading';
    reading.setAttribute('aria-live', 'polite');
    const engineering = element('output');
    engineering.className = 'ringworld-engineering';
    reading.setAttribute('aria-atomic', 'true');
    const stage = stages?.createStage(stageHost);
    stageHost.append(reading, engineering);
    const advancedFields = [physics, radiusInput, periodInput, rpm, speed, gravity,
      brief.querySelector('[name=rotation_direction]'), flux, brief.querySelector('[name=ring_rim_sea_percent]'), transit,
      lampOffset, lampSwing, greenhouse, trench, catchment, keel,
      ...['craton_warp', 'max_orogeny_m', 'flat_wind_turn_deg'].map(key => brief.querySelector('[name=' + key + ']'))];
    function refresh(changed) {
      if (changed === scale && SCALES[scale.value]) {
        for (const [key, value] of Object.entries(SCALES[scale.value])) {
          const field = form.elements[key];
          field.value = value;
          if (field.type === 'number') field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
        }
        if (scale.value === 'au') {
          physics.value = 'override';
          Object.assign(spin, {radius: AU_KM, period: 0});
        } else if (currentScale === 'au') {
          physics.value = 'linked';
          Object.assign(spin, {radius: 0, period: 0});
        }
      }
      const advanced = depth.value === 'advanced';
      for (const input of advancedFields) input.parentElement.hidden = !advanced;
      const overridden = physics.value === 'override';
      const tau = 2 * Math.PI;
      if (changed === physics) {
        spin.radius = overridden ? radiusInput.valueAsNumber : 0;
        spin.period = overridden ? periodInput.valueAsNumber : 0;
      }
      radiusInput.min = overridden ? '0.000001' : String(Number(circumference.min) / tau);
      radiusInput.max = overridden ? '1000000000' : String(Number(circumference.max) / tau);
      radiusInput.step = 'any';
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
      } else if (overridden) {
        if (changed === radiusInput) spin.radius = radiusInput.valueAsNumber;
        if (spin.radius !== 0) radius = spin.radius;
      }
      if (scale.value === 'au' && (radius !== AU_KM || circumference.valueAsNumber !== SCALES.au.flat_width_km)) {
        scale.value = 'custom';
      }
      currentScale = scale.value;
      const dimensionHelp = overridden
        ? t('The mapped length and physical radius are independent in Author override. The map can show just one stretch of a larger ring.')
        : circumference.validity.rangeOverflow
          ? t('A linked ring can be at most {length} km around. Use Author override for a larger physical radius.', {
            length: figure(circumference.max),
          }) : '';
      dimensionNote.hidden = !dimensionHelp;
      if (dimensionNote.textContent !== dimensionHelp) dimensionNote.textContent = dimensionHelp;
      let hours = tau * Math.sqrt(radius * 1000 / gravity.valueAsNumber) / 3600;
      if (changed === rpm) hours = 1 / (rpm.valueAsNumber * 60);
      else if (changed === speed) hours = tau * radius / (3600 * speed.valueAsNumber);
      else if (changed === periodInput) hours = periodInput.valueAsNumber;
      else if (overridden && spin.period !== 0) hours = spin.period;
      if (overridden && [periodInput, rpm, speed].includes(changed)) spin.period = hours;
      if (!overridden && [periodInput, rpm, speed].includes(changed) && hours > 0) {
        gravity.value = String(radius * 1000 * (tau / (hours * 3600)) ** 2);
      }
      for (const [input, value] of [[radiusInput, radius], [periodInput, hours],
        [rpm, 1 / (60 * hours)], [speed, tau * radius / (3600 * hours)]]) {
        if (input !== changed) input.value = !Number.isFinite(value) ? ''
          : input === radiusInput || (input === periodInput && overridden && spin.period !== 0)
            ? String(value) : String(Number(value.toPrecision(12)));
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
      for (const key of ['target_land_fraction', 'max_orogeny_m', 'craton_warp', 'trench_depth_m']) {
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
      for (const control of [rim, spill, wear]) {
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
      for (const input of [globeMode, phase, landMode, biomeSource]) {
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
          factor: figure(squeeze, {maximumFractionDigits: 1}),
        }) : t('Stretched to fit: the globe’s poles run along the rims.');
      globe.setCustomValidity(globe.selectedOptions[0]?.disabled ? t('Choose a saved globe with terrain.') : '');
      pickerHost.hidden = !globe.value || !picker;
      // A wrapped globe's saved node also shifts its seam.
      picker?.update({globe: globe.value, mode: globeMode.value, inclination: inclination.valueAsNumber,
        node: wrapped ? saved.ring_node_deg || 0 : node.valueAsNumber, phase: phase.valueAsNumber,
        width: width.valueAsNumber, length: circumference.valueAsNumber});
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
      const format = value => figure(value, {maximumSignificantDigits: 4});
      let summary = Number.isFinite(hours) ? t('Radius {radius} km · spin period {hours} h', {
        radius: format(radius), hours: format(hours),
      }) : '';
      if (overridden && Number.isFinite(radius)) summary += ' · ' + mappedDimensions(radius);
      const acceleration = radius * 1000 * (tau / (hours * 3600)) ** 2;
      if (overridden && hours > 0 && radius > 0) {
        summary += ' · ' + t('Gravity from spin: {spin} m/s² · effective gravity: {gravity} m/s²', {
          spin: format(acceleration), gravity: format(gravity.valueAsNumber),
        });
      }
      if (reading.textContent !== summary) reading.textContent = summary;
      const cells = DETAIL_CELLS[form.elements.detail?.value] || DETAIL_CELLS.sketch;
      const cell = Math.sqrt(circumference.valueAsNumber * width.valueAsNumber / cells);
      scaleNote.textContent = cell < 1 ? t('Each map cell spans about {cell} m at this detail.', {cell: format(cell * 1000)})
        : t('Each map cell spans about {cell} km at this detail.', {cell: format(cell)});
      if (scale.value === 'habitat' && !field) {
        scaleNote.textContent += ' ' + t('The map is the whole inner floor of a cylinder lit through its sky windows. Its mountains are landscaped hills and its weather one air mass; end walls as tall as the radius close it and hold all its air.');
      } else if (scale.value === 'huge') {
        scaleNote.textContent += ' ' + t('This is the most floor the map holds. Coasts, valleys and towns finer than a cell are averaged, the weather is solved on a coarser grid and one lighting cycle serves the whole belt. A ring round a star is far larger: treat this map as one stretch of it and set its radius under Author override.');
      }
      const wearFactor = {none: 1, weathered: .90, ancient: .70}[wear.value];
      const crest = field ? 0 : rim.valueAsNumber * wearFactor;
      const dome = air.value === 'dome';
      const habitat = habitatPhysics({radius_km: radius, gravity: gravity.valueAsNumber, rim_m: crest, air_holder: air.value,
        speed_kms: tau * radius / (3600 * hours)});
      const percent = value => figure(value * 100, {maximumFractionDigits: 2});
      const lines = [field ? t('A transparent field holds the air at both edges: walk to the rim and look out into space.')
        : dome ? t('The roof seals both ends and holds all the air.')
        : t('Air held by the rim walls: {share}% at {temperature}', {share: percent(habitat.air_retained), temperature: window.AtlasUnits.format('temperature-c', 15)})];
      if (!field && habitat.air_warning) {
        lines.push(t('The rim walls are too low to hold the air: {lost}% spills over the rims. Raise them to about {needed} m.', {
          lost: percent(1 - habitat.air_retained),
          needed: figure(Math.ceil(habitat.scale_height_km * Math.log(100) / 5) * 5000),
        }));
      }
      lines.push(t('Floor material needed: {strength} MJ/kg ({material})', {
        strength: format(habitat.hoop_specific_strength_jkg / 1e6), material: t(MATERIAL_WORDS[habitat.material]),
      }));
      if (keel.valueAsNumber > 0) {
        lines.push(t('Keel thickness describes the foundation below the floor. The hoop estimate uses rim speed alone.'));
      }
      if (light.value === 'central') lines.push(t('A ring round its own sun drifts off-centre without station-keeping thrusters.'));
      if (overridden && (lore.value.trim() || Math.abs(acceleration - gravity.valueAsNumber) > 1e-6 * gravity.valueAsNumber)) {
        lines.push(t('Gravity is the author’s, not the spin’s alone; these readings use it.'));
      }
      engineering.textContent = Number.isFinite(habitat.hoop_specific_strength_jkg) ? lines.join(' · ') : '';
      engineering.dataset.warning = !field && habitat.air_warning ? 'air' : '';
      // The band and the section show what these numbers say, to scale.
      const daylight = form.elements.ring_daylight.value === 'custom' ? fraction.valueAsNumber
        : Number(form.elements.ring_daylight.value);
      const lamp = light.value === 'central' ? {offset_deg: lampOffset.valueAsNumber || 0, swing_deg: lampSwing.valueAsNumber || 0} : null;
      const floorLight = floorSunlight({light: light.value, flux: flux.valueAsNumber, daylight, radius_km: radius,
        width_km: width.valueAsNumber, lamp});
      const offset = greenhouse.valueAsNumber || 0;
      const freezing = snowballFloor(offset);
      const lightWords = {floor: figure(Math.round(floorLight)), line: figure(Math.round(freezing)),
        percent: figure(Math.max(1, Math.round((floorLight / freezing - 1) * 100)))};
      const frozen = floorLight < freezing;
      const near = !frozen && floorLight < freezing * (1 + NEAR_SNOWBALL_SHARE);
      lightNote.textContent = !Number.isFinite(floorLight) || floorLight <= 0 ? ''
        : frozen ? t('The floor gets {floor} W/m² of light, averaged over day and night: under the {line} W/m² a belt needs to stay above freezing, so this ring freezes over.', lightWords)
          : near ? t('The floor gets {floor} W/m² of light, averaged over day and night: only {percent}% above the {line} W/m² under which the whole belt freezes over at once.', lightWords)
            : t('The floor gets {floor} W/m² of light, averaged over day and night; Earth averages 340.', lightWords);
      if (advanced || offset) lightNote.textContent += ' ' + t('Greenhouse offset {offset}', {
        offset: units.format('temperature-delta-c', offset, {sign: true}),
      });
      lightNote.dataset.warning = frozen ? 'frozen' : near ? 'near' : '';
      const shown = [width.valueAsNumber, radius, rim.valueAsNumber, habitat.scale_height_km];
      if (stage && shown.every(value => Number.isFinite(value) && value >= 0) && radius > 0 && width.valueAsNumber > 0) {
        stage.update({width_km: width.valueAsNumber, radius_km: radius, rim_km: crest / 1000, field,
          keel_km: keel.validity.valid ? keel.valueAsNumber : 0,
          holder: air.value, edge: edge.value, wear: field ? 'none' : wear.value,
          sectionChoices: [air.value === 'terraces' || dome ? air.selectedOptions[0].text : '',
            edge.value === 'natural' ? '' : edge.selectedOptions[0].text,
            field || wear.value === 'none' ? '' : wear.selectedOptions[0].text].filter(Boolean).join(' · '),
          air_km: habitat.scale_height_km, sea_share: (Number(form.elements.ring_rim_sea_percent.value) || 0) / 100,
          light: light.value, screens: screens.valueAsNumber || 1, daylight: Number.isFinite(daylight) ? daylight : 0.5,
          lamp});
      }
      // A fieldset whose every field is put away goes with them.
      for (const set of brief.querySelectorAll('fieldset')) {
        set.toggleAttribute('data-empty', ![...set.children].some(child => child.tagName !== 'LEGEND' && !child.hidden));
      }
      steps.summarise();
      updateStrip();
    }

    /* Build's summary: each earlier step in a line, with the way back to it. */
    let chosen = null;
    const chosenSeed = () => chosen ? t('Selected seed {seed}', {seed: chosen.seed})
      : form.elements.seed.value ? t('Seed {seed}', {seed: form.elements.seed.value}) : t('A new random seed');
    function mappedDimensions(radius) {
      return t('Mapped stretch {length} · physical circumference {around}', {
        length: distance(circumference.valueAsNumber || 0), around: distance(2 * Math.PI * radius),
      });
    }
    function rows() {
      const said = control => control.selectedOptions?.[0]?.textContent || control.value;
      const terrain = globe.value ? [said(globe), said(globeMode), said(landMode), said(biomeSource)]
        : [said(landform), t('Land share {share}%', {share: Math.round(Number(form.elements.target_land_fraction.value) * 100)})];
      if (edge.value !== 'natural') terrain.push(said(edge));
      return {
        size: [said(scale), physics.value === 'override'
          ? mappedDimensions(radiusInput.valueAsNumber || 0)
          : t('{length} round, {width} across', {length: distance(circumference.valueAsNumber || 0),
            width: distance(width.valueAsNumber || 0)}),
        ...(physics.value === 'override' ? [t('Belt width {width}', {width: distance(width.valueAsNumber || 0)})] : []),
        said(air), ...(!wear.disabled && wear.value !== 'none' ? [said(wear)] : []),
        ...(keel.valueAsNumber > 0 ? [t('Keel {thickness} thick', {thickness: distance(keel.valueAsNumber)})] : [])],
        light: [said(light), t('{flux} W/m²', {flux: figure(flux.value)}),
          ...(light.value === 'orbital' ? [] : [said(form.elements.ring_daylight)])],
        terrain,
        candidates: [chosenSeed()],
      };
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
    // The step bar, the step's lead, Back and Next, and Build's summary.
    // Every step can be opened at any time, and nothing typed on one is
    // lost by going to another. Next checks the step's own fields; one
    // Simple put away is brought back by Advanced so its problem shows.
    const steps = window.AtlasPlanarSteps.attach({dialog, form, header, close, main, brief, footer, submit,
      story: {shape: 'ringworld', saved: source?.settings, presets: {recipe: recipes, scale: SCALES}},
      steps: STEPS, edit: source?.edit, label: 'Ringworld steps', summaryTitle: 'Your ring', rows, onStep: updateStrip,
      onReveal: control => {
        if (control.closest('label')?.hidden && depth.value !== 'advanced') {
          depth.value = 'advanced';
          refresh();
        }
      }});
    form.append(main, stageHost, footer);
    dialog.append(header, form);
    document.body.append(dialog);

    let globeSeed;
    function updateStrip() {
      if (!dialog.open || form.dataset.step !== 'terrain' || !globe.value || !globe.validity.valid) {
        setStrip(null);
        return;
      }
      const body = payload();
      if (chosen) body.seed = chosen.seed;
      setStrip(body);
    }
    dialog.addEventListener('close', () => setStrip(null));

    function payload() {
      const {name, seed, detail, custom_daylight, recipe, scale: _scale, count, controls, brightness, physics,
        radius, period, rpm, speed, ring_globe_biomes, trench_depth_m, river_threshold_km2, atmospheric_greenhouse_c, ...settings}
        = Object.fromEntries(new FormData(form));
      if (source || physics === 'override') {
        settings.ring_spin_hours = spin.period;
        settings.ring_radius_km = spin.radius;
      }
      if (physics === 'linked' && !source) settings.ring_physics_note = '';
      if (settings.ring_daylight === 'custom') settings.ring_daylight = custom_daylight;
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages' || key === 'ring_spill_mountains') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'rotation_direction', 'ring_landform', 'ring_globe', 'ring_light_source', 'ring_physics_note', 'ring_air_holder',
          'ring_globe_mode', 'ring_globe_land_mode', 'ring_edge_treatment', 'ring_wall_wear'].includes(key)) {
          settings[key] = Number(settings[key]);
        }
      }
      const trenchDepth = -Number(trench_depth_m);
      if (trench_depth_m !== undefined && (source || trenchDepth !== DEFAULT_TRENCH_M)) settings.trench_depth_m = trenchDepth;
      if (source || catchmentKm2 !== DEFAULT_CATCHMENT_KM2) settings.river_threshold_km2 = catchmentKm2;
      if (source || Number(atmospheric_greenhouse_c)) settings.atmospheric_greenhouse_c = Number(atmospheric_greenhouse_c);
      // A blank seed still chooses random terrain. Hold it for this globe so
      // the strip, first candidate and direct build use the very same rim noise.
      let resolvedSeed = seed === '' ? undefined : Number(seed);
      if (globe.value && resolvedSeed === undefined) {
        globeSeed ??= crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648;
        resolvedSeed = globeSeed;
      }
      // Keep the saved values of disabled advanced controls. Inheritance only
      // applies while a globe is selected and its land biomes are requested.
      const variantSettings = {...saved, ...settings};
      if (!variantSettings.ring_keel_thickness_km) delete variantSettings.ring_keel_thickness_km;
      if (edge.value === 'natural') delete variantSettings.ring_edge_treatment;
      if (wear.disabled || wear.value === 'none') delete variantSettings.ring_wall_wear;
      if (ring_globe_biomes === 'yes') variantSettings.ring_globe_biomes = true;
      else delete variantSettings.ring_globe_biomes;
      return {kind: 'ringworld', name, detail, settings: variantSettings, seed: resolvedSeed};
    }

    const status = element('p');
    status.className = 'ring-steps-status';
    const workshop = window.AtlasPlanarWorkshop.attach({edit: source?.edit, ring: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload, onRender: ({selected, candidates}) => {
        // The band wears the chosen candidate, or the first one found.
        chosen = selected;
        updateStrip();
        stage?.setPicture((selected || candidates[0])?.image || null);
        steps.summarise();
      }});
    steps.adopt(status);
    brief.addEventListener('input', event => {
      if (event.target === catchment) catchmentKm2 = units.areaKm2(catchment.value, catchmentSystem);
      if (event.target === recipe && recipes[recipe.value]) {
        for (const [key, value] of Object.entries(recipes[recipe.value])) form.elements[key].value = value;
      } else if (event.target.name in recipes.garden) recipe.value = 'custom';
      refresh(event.target);
      if (['controls', 'physics', 'ring_physics_note', 'brightness', 'ring_light_source', 'period', 'rpm', 'speed', 'name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'gravity', 'rotation_direction', 'ring_daylight', 'ring_screens', 'custom_daylight',
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg', 'ring_transit_kmh',
        'ring_lamp_offset_deg', 'ring_lamp_swing_deg', 'ring_keel_thickness_km'].includes(event.target.name)) return;
      workshop.reset();
    });
    if (source) dialog.addEventListener('close', () => dialog.remove(), {once: true});
    if (source) {
      const values = {...saved, seed: source.seed, detail: source.detail, recipe: 'custom'};
      values.controls = 'advanced';
      values.physics = values.ring_spin_hours || values.ring_radius_km ? 'override' : 'linked';
      if (values.ring_globe) globe.add(new Option(values.ring_globe, values.ring_globe));
      values.ring_globe_biomes = values.ring_globe_biomes ? 'yes' : 'no';
      values.generated_languages = values.generated_languages === false ? 'no' : 'yes';
      values.ring_spill_mountains = values.ring_spill_mountains ? 'yes' : 'no';
      const floor = Number(values.flat_width_km) || 12000;
      values.scale = spin.radius === AU_KM && floor === SCALES.au.flat_width_km ? 'au'
        : floor < 500 ? 'habitat' : floor >= 30000 ? 'huge' : 'ring';
      if (values.trench_depth_m != null) values.trench_depth_m = -values.trench_depth_m;
      if (values.ring_daylight != null && ![0.25, 0.5, 0.75, 1].includes(values.ring_daylight)) {
        values.custom_daylight = values.ring_daylight;
        values.ring_daylight = 'custom';
      }
      for (const [key, value] of Object.entries(values)) {
        const field = form.elements[key];
        if (!field || value == null) continue;
        field.value = value;
        if (field.type === 'number' && field.step !== '1' && ![trench, catchment, greenhouse, keel].includes(field)) {
          field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
        }
      }
    }
    steps.goTo('size', {focus: false});
    refresh();
    dialog.showModal();
    function refreshSources() {
      showCatchmentUnits();
      unitObserver.observe(document.documentElement, {attributes: true, attributeFilter: ['data-unit-system']});
      listGlobes();
    }
    dialog.addEventListener('refresh-globes', refreshSources);
    refreshSources();
  }
  window.AtlasRingworldCreate = Object.freeze({open, physics: habitatPhysics});
})();

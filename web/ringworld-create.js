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
     ring (air_retained, engineering, hoop_specific_strength): the share of
     an isothermal atmosphere below the rim walls' tops in the spin's falling
     gravity, and the specific strength the spinning floor's hoop tension
     asks. A thin ring carrying only itself needs rim speed squared; a keel
     beneath the floor is dead mass the floor also carries, so it adds its
     share of the floor's 1 km structural slab. Create assumes a 15 Celsius
     belt before the ring is built. */
  const AIR_MOLAR_KG = 0.0289644;
  const GAS_CONSTANT = 8.314462618;
  const AIR_HELD_WARNING = 0.99;
  const NOMINAL_SURFACE_K = 288.15;
  const FLOOR_STRUCTURE_KM = 1;
  const MATERIALS = [['steel', 2.5e5], ['kevlar', 2.5e6], ['carbon_fibre', 3.5e6], ['nanotubes', 4.7e7]];
  const MATERIAL_WORDS = {
    steel: 'High-strength steel', kevlar: 'Aramid fibre', carbon_fibre: 'Carbon fibre',
    nanotubes: 'Carbon nanotubes', beyond: 'Beyond known materials',
  };
  function habitatPhysics({radius_km, gravity, rim_m, speed_kms, air_holder, keel_km = 0,
    temperature_k = NOMINAL_SURFACE_K}) {
    const radius = radius_km * 1000;
    const rst = GAS_CONSTANT * temperature_k / AIR_MOLAR_KG;
    let held = 0;
    const closed = air_holder === 'dome' || rim_m >= radius;
    if (closed || air_holder === 'field') held = 1;
    else if (rim_m > 0) {
      const potential = gravity * (rim_m - rim_m * rim_m / (2 * radius));
      held = -Math.expm1(-potential / rst) / -Math.expm1(-gravity * radius / (2 * rst));
    }
    const need = (speed_kms * 1000) ** 2 * (1 + Math.max(0, keel_km) / FLOOR_STRUCTURE_KM);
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
  const EARTH_WM2 = 1361;
  const DEFAULT_ORBIT_WM2 = 1512;
  const DEFAULT_PAIRED_RADIUS = {orbit: 18000, inside: 10000, outside: 6671};
  const snowballFloor = greenhouse => (203.3 - 2.09 * greenhouse) / (1 - 0.3);
  const NEAR_SNOWBALL_SHARE = 0.1;
  function pairedFloorSunlight({mode, flux, radius_km, planet_radius_km, tilt_deg = 0, axial_tilt_deg = 23.4}) {
    const r = Math.max(1.0001, radius_km / Math.max(1, planet_radius_km));
    const ob = axial_tilt_deg * Math.PI / 180;
    const inc = tilt_deg * Math.PI / 180;
    const ny = -Math.sin(inc), nz = Math.cos(inc);
    let sum = 0;
    for (let m = 0; m < 12; m++) {
      const lon = 2 * Math.PI * ((m + 0.5) / 12 - 0.25);
      const sy = Math.sin(lon) * Math.cos(ob);
      const sz = Math.sin(lon) * Math.sin(ob);
      const axial = sy * ny + sz * nz;
      const sPerp = Math.sqrt(Math.max(0, 1 - axial * axial));
      if (mode === 'outside') {
        sum += flux * sPerp / Math.PI;
      } else {
        const threshold = Math.sqrt(Math.max(0, r * r - 1));
        const angle = Math.acos(Math.max(-1, Math.min(1, threshold / Math.max(r * sPerp, 1e-12))));
        const overlap = Math.min(angle, Math.PI / 2);
        const qSun = flux * sPerp * (1 - Math.sin(overlap)) / Math.PI;
        const fp = 1 / (r * r);
        const qVis = flux * (8 / (3 * Math.PI * Math.PI)) * 0.30 * fp;
        const qIr = flux * 0.25 * fp;
        sum += qSun + qVis + qIr;
      }
    }
    return sum / 12;
  }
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
  // At least a fifth of the belt stays in air (world/ringworld.max_field_inset_km).
  const FIELD_INSET_SHARE = 0.4;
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
  const ROLE_LABELS = {primary: 'Primary', inner: 'Inner', middle: 'Middle', outer: 'Outer'};
  const DETAIL_LABELS = {sketch: 'Sketch', quick: 'Quick', full: 'Full'};
  /* Built-in ring-system presets (matching world/ring_system.py). */
  const SYSTEM_PRESETS = {
    coplanar: [
      {id: 'ring-1', name: 'Inner Band', role: 'inner', tilt_deg: 0, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 12000, flat_height_km: 1500, ring_rim_height_m: 50000, stellar_irradiance_wm2: 980, ring_landform: 'spine', target_land_fraction: 0.42}},
      {id: 'ring-2', name: 'Primary Ring', role: 'primary', tilt_deg: 0, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 22000, flat_height_km: 2400, ring_rim_height_m: 50000, stellar_irradiance_wm2: 825, ring_landform: 'continental', target_land_fraction: 0.35}},
      {id: 'ring-3', name: 'Outer Halo', role: 'outer', tilt_deg: 0, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 36000, flat_height_km: 3000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 740, ring_landform: 'archipelago', target_land_fraction: 0.24}},
    ],
    crossed: [
      {id: 'ring-1', name: 'First Band', role: 'inner', tilt_deg: 54, node_deg: 0, precession_k: 31,
        settings: {flat_width_km: 16000, flat_height_km: 1000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 960, ring_landform: 'braided', target_land_fraction: 0.48}},
      {id: 'ring-2', name: 'Second Band', role: 'middle', tilt_deg: 40, node_deg: 72, precession_k: 23,
        settings: {flat_width_km: 21000, flat_height_km: 1000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 890, ring_landform: 'strait', target_land_fraction: 0.40}},
      {id: 'ring-3', name: 'Third Band', role: 'primary', tilt_deg: 26, node_deg: 144, precession_k: 17,
        settings: {flat_width_km: 26500, flat_height_km: 1000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 825, ring_landform: 'continental', target_land_fraction: 0.35}},
      {id: 'ring-4', name: 'Fourth Band', role: 'middle', tilt_deg: 14, node_deg: -144, precession_k: 11,
        settings: {flat_width_km: 32075, flat_height_km: 1000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 780, ring_landform: 'archipelago', target_land_fraction: 0.28}},
      {id: 'ring-5', name: 'Fifth Band', role: 'outer', tilt_deg: 0, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 38000, flat_height_km: 1000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 730, ring_landform: 'spine', target_land_fraction: 0.30}},
    ],
    roles: [
      {id: 'ring-1', name: 'Inner Ring', role: 'inner', tilt_deg: 8, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 10000, flat_height_km: 1400, ring_rim_height_m: 50000, stellar_irradiance_wm2: 980, ring_landform: 'spine', target_land_fraction: 0.45}},
      {id: 'ring-2', name: 'Primary Ring', role: 'primary', tilt_deg: 0, node_deg: 0, precession_k: 0,
        settings: {flat_width_km: 18000, flat_height_km: 2200, ring_rim_height_m: 50000, stellar_irradiance_wm2: 825, ring_landform: 'continental', target_land_fraction: 0.35}},
      {id: 'ring-3', name: 'Middle Ring', role: 'middle', tilt_deg: 12, node_deg: 90, precession_k: 0,
        settings: {flat_width_km: 27000, flat_height_km: 2600, ring_rim_height_m: 50000, stellar_irradiance_wm2: 775, ring_landform: 'braided', target_land_fraction: 0.32}},
      {id: 'ring-4', name: 'Outer Ring', role: 'outer', tilt_deg: 18, node_deg: -90, precession_k: 0,
        settings: {flat_width_km: 38000, flat_height_km: 3000, ring_rim_height_m: 50000, stellar_irradiance_wm2: 725, ring_landform: 'archipelago', target_land_fraction: 0.22}},
    ],
  };
  const RING_FORM_KEYS = [
    'scale', 'recipe', 'flat_width_km', 'flat_height_km', 'gravity', 'physics',
    'ring_physics_note', 'rotation_direction', 'ring_air_holder', 'ring_field_inset_km', 'ring_wall_wear',
    'ring_rim_height_m', 'ring_keel_thickness_km', 'ring_rim_sea_percent', 'ring_transit_kmh',
    'ring_light_source', 'brightness', 'stellar_irradiance_wm2', 'atmospheric_greenhouse_c',
    'ring_daylight', 'ring_screens', 'custom_daylight', 'day_length_hours',
    'ring_lamp_offset_deg', 'ring_lamp_swing_deg',
    'ring_globe', 'ring_globe_mode', 'ring_inclination_deg', 'ring_node_deg',
    'ring_globe_phase_deg', 'ring_globe_land_mode', 'ring_globe_biomes', 'ring_path_offsets',
    'ring_landform', 'ring_sectors', 'ring_pattern_strength', 'ring_spill_mountains',
    'ring_edge_treatment', 'target_land_fraction', 'craton_warp', 'max_orogeny_m',
    'trench_depth_m', 'flat_wind_turn_deg',
    'detail', 'seed', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
  ];

  /* The workshop's steps, in order, each with its lead. Every control lives
     on one step, but the form is still one form: each field reaches the
     server under the name it always had, so saved recipes, Advanced and the
     API read the same keys. */
  const STEPS = [
    ['size', 'Size & air', ['The inner belt wraps from east to west. Its two rims bound the map.',
      'Set how big the ring is, how it spins and what holds its air.']],
    ['light', 'Light', ['Choose what lights the floor, how bright it is, and how day and night pass over it.']],
    ['terrain', 'Terrain', ['Let the workshop raise the land, or draw the belt from one of your saved globes.']],
    ['candidates', 'Candidates', ['Search seeds and land layouts to compare belts made from these settings, or go on to Build without choosing one.']],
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

  function open(source = null, requestedArrangement = null) {
    const dialogId = source?.edit ? 'ringworld-edit-dialog' : source ? 'ringworld-variant-dialog' : 'ringworld-dialog';
    const currentLang = document.documentElement.lang || 'en';
    let existing = document.getElementById(dialogId);
    if (existing && existing.dataset.lang !== currentLang) {
      if (existing.open) existing.close();
      existing.remove();
      existing = null;
    }
    if (existing) {
      if (!existing.open) {
        existing.showModal();
        existing.dispatchEvent(new Event('refresh-globes'));
      }
      if (requestedArrangement) {
        const select = existing.querySelector('[name="ring_arrangement"]');
        if (select) {
          select.value = requestedArrangement;
          select.dispatchEvent(new Event('input', {bubbles: true}));
        }
      } else if (!source) {
        const select = existing.querySelector('[name="ring_arrangement"]');
        if (select && select.value === 'planet_ring') {
          select.value = 'single';
          select.dispatchEvent(new Event('input', {bubbles: true}));
        }
      }
      return;
    }
    const stages = window.AtlasRingworldStage;
    const units = window.AtlasUnits;
    const saved = source?.settings || {};
    const spin = {radius: saved.ring_radius_km || 0, period: saved.ring_spin_hours || 0};
    const dialog = element('dialog');
    dialog.id = dialogId;
    dialog.dataset.lang = currentLang;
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
    // Ring arrangement: single ring (default) or a named system of 2–5 rings
    // orbiting one shared star. Reuses every per-ring control below.
    section('Ring arrangement', 'size');
    group.classList.add('ring-wide', 'ring-system-setup');
    const systemSetupGroup = group;
    const arrangement = choice('ring_arrangement', 'Arrangement', [
      ['single', 'Single ring'], ['system', 'Ring system (2–5 rings)'], ['planet_ring', 'Planet + ring'],
    ]);
    arrangement.title = t('Choose a single ring, a multi-ring system, or a planet with an inhabited ring.');
    const systemPreset = choice('system_preset', 'System preset', [
      ['coplanar', 'Coplanar nested'],
      ['crossed', 'Crossed gimbal (Helios-like)'],
      ['roles', 'Role-based (Primary / Inner / Middle / Outer)'],
      ['custom', 'Custom'],
    ]);
    const systemCount = choice('system_ring_count', 'Rings in system', [
      ['2', '2 rings'], ['3', '3 rings'], ['4', '4 rings'], ['5', '5 rings'],
    ]);
    systemCount.value = '3';
    const sharedStory = choice('shared_story', 'Shared story', [
      ['no', 'Independent per ring'],
      ['yes', 'Shared story across all rings'],
    ]);
    const sharedStoryNote = note();
    sharedStoryNote.textContent = t('One history across the system: peoples can span rings, with inter-ring trade, travel routes, shared lore and Chronicle.');
    if (source?.edit || (source && !source.ring_system)) systemSetupGroup.hidden = true;

    const paired = () => arrangement.value === 'planet_ring';
    section('Planet + ring', 'size');
    const planetGroup = group;
    const mode = choice('habitat_mode', 'Habitat mode', [
      ['orbit', 'Orbiting habitat'], ['inside', 'Inner surface · spin gravity'],
      ['outside', 'Outer highway · planet gravity'],
    ]);
    const fate = choice('home_fate', 'Home world', [['', 'Earth-like'],
      ['ruined', 'Ruined home + Hubris ring'], ['recovering', 'Recovering home + Backup colony ring']]);
    const home = field('home_name', 'Planet name', element('input'));
    home.maxLength = 120;
    home.placeholder = t('Home world');
    const pairRingName = field('ring_pair_name', 'Ring name', element('input'));
    pairRingName.maxLength = 120;
    pairRingName.placeholder = t('Habitat');
    const homeBrief = field('home_thesis', 'Your world in a few sentences', element('textarea'));
    const homeLand = choice('home_land', 'Land shape', [
      ['balanced', 'Balanced Continents'], ['archipelago', 'Shattered Archipelago'],
      ['pangaea', 'One Great Continent'], ['inland_sea', 'The Inner Sea'],
      ['twin_hemispheres', 'Twin Worlds'],
    ]);
    const homeClimate = choice('home_climate', 'Planet climate', [
      ['auto', 'Earth-like'], ['cold', 'Cold world'], ['warm', 'Warm world'],
      ['arid', 'Arid world'], ['lush', 'Lush world'],
    ]);
    const orbitRadius = number('orbit_radius', 'Physical radius (km)', 18000, 6372, 1000000, 'any');
    const orbitTilt = number('orbit_tilt', 'Plane tilt (°)', 0, 0, 90, 'any');
    const homeRadius = number('home_radius_km', 'Planet radius (km)', 6371, 800, 40000, 'any');
    const homeTilt = number('home_axial_tilt_deg', 'Planet axial tilt (°)', 23.4, 0, 90, 'any');
    let pairedRadiusEdited = false;
    // Edit world setup on an existing ring system: toggle Shared story, clock,
    // eclipses and the active ring's plane tilt without replacing the system.
    const isSystemEdit = Boolean(source?.edit && (source?.ring_system?.planet || source?.ring_system?.rings?.length >= 2));
    let editSharedStory = null;
    let editSystemEclipses = null;
    let editSystemPrecession = null;
    let editSyzygyDays = null;
    let editPlaneTilt = null;
    let editPlaneNode = null;
    if (isSystemEdit) {
      section('Ring system', 'size');
      group.classList.add('ring-wide', 'ring-system-edit');
      const sysEdit = source.ring_system;
      const activePlane = sysEdit.active_ring?.plane || {};
      const sysClock = sysEdit.clock || {};
      editSharedStory = choice('edit_shared_story', 'Shared story', [
        ['no', 'Independent per ring'],
        ['yes', 'Shared story across all rings'],
      ]);
      editSharedStory.value = sysEdit.shared_story ? 'yes' : 'no';
      editSystemEclipses = choice('edit_system_eclipses', 'Eclipses from inner rings', [
        ['yes', 'On'], ['no', 'Off'],
      ]);
      editSystemEclipses.value = sysClock.eclipses_enabled === false ? 'no' : 'yes';
      editSystemPrecession = choice('edit_system_precession', 'Gimbal precession', [
        ['no', 'Off'], ['yes', 'On'],
      ]);
      editSystemPrecession.value = sysClock.precession_enabled ? 'yes' : 'no';
      editSyzygyDays = number('edit_syzygy_days', 'Syzygy cycle (days)', Number(sysClock.syzygy_days) || 360, 1, 100000, 'any');
      editPlaneTilt = number('edit_ring_plane_tilt_deg', 'Plane tilt (°)', Number(activePlane.tilt_deg) || 0, 0, 90, 'any');
      editPlaneNode = number('edit_ring_plane_node_deg', 'Plane node (°)', Number(activePlane.node_deg) || 0, -180, 180, 'any');
      if (sysEdit.planet) {
        for (const control of [editSystemEclipses, editSystemPrecession, editSyzygyDays, editPlaneTilt, editPlaneNode]) {
          control.disabled = control.parentElement.hidden = true;
        }
      }
      const editNote = note();
      editNote.textContent = t('Toggling Shared story keeps every ring’s terrain and climate and rebuilds the system’s shared peoples, trade routes and Chronicle.');
    }

    // Ring selector strip: shown across Size, Light, Terrain and Candidates in
    // system mode so every existing control edits the currently selected ring.
    const ringBar = element('div');
    ringBar.className = 'ring-wide ring-system-bar';
    ringBar.dataset.step = 'size light terrain candidates';
    ringBar.hidden = true;
    const ringBarLabel = element('span', 'Editing ring');
    ringBarLabel.className = 'ring-system-bar-label';
    const ringBarButtons = element('div');
    ringBarButtons.className = 'ring-system-tabs';
    ringBarButtons.setAttribute('role', 'group');
    ringBarButtons.setAttribute('aria-label', t('Rings in this system'));
    ringBar.append(ringBarLabel, ringBarButtons);
    brief.append(ringBar);

    section('Selected ring', 'size');
    group.classList.add('ring-wide', 'ring-system-active');
    const activeRingGroup = group;
    const ringMemberName = field('ring_member_name', 'Ring name', element('input'));
    ringMemberName.maxLength = 120;
    const ringMemberRole = choice('ring_member_role', 'Ring role', [
      ['primary', 'Primary'], ['inner', 'Inner'], ['middle', 'Middle'], ['outer', 'Outer'],
    ]);
    const ringPlaneTilt = number('ring_plane_tilt_deg', 'Plane tilt (°)', 0, 0, 90, 'any');
    const ringPlaneNode = number('ring_plane_node_deg', 'Plane node (°)', 0, -180, 180, 'any');
    activeRingGroup.hidden = true;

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
    // A field may stand in from each edge (RF-1). The control shows the
    // reader's units; the hidden field carries kilometres to the build.
    const insetKm = element('input');
    Object.assign(insetKm, {type: 'hidden', name: 'ring_field_inset_km', value: '0'});
    group.append(insetKm);
    const inset = number('ring_field_inset', 'Field set in from the edge ({unit})', 0, 0, 800, 'any');
    inset.step = 'any';
    let insetSystem;
    const insetShown = km => Number((units.convert('distance-km', km, insetSystem) ?? 0).toFixed(3));
    function showInsetUnits() {
      insetSystem = units.current();
      inset.max = String(insetShown(FIELD_INSET_SHARE * (width.valueAsNumber || 0)));
      inset.value = String(insetShown(Number(insetKm.value) || 0));
      inset.parentElement.firstElementChild.textContent = t('Field set in from the edge ({unit})', {
        unit: t(units.unit('distance-km', insetSystem)),
      });
    }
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
    const starNote = note();
    starNote.textContent = t('All rings in this system share this star. Incident light and climate can still vary per ring.');
    starNote.hidden = true;
    const systemEclipses = choice('system_eclipses', 'Eclipses from inner rings', [
      ['yes', 'On'], ['no', 'Off'],
    ]);
    const systemPrecession = choice('system_precession', 'Gimbal precession', [
      ['no', 'Off'], ['yes', 'On'],
    ]);
    const systemSyzygyDays = number('system_syzygy_days', 'Syzygy cycle (days)', 360, 1, 100000, 'any');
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
    // A form snapshot stores strings. Decode the points only at the
    // preview/build boundary, and omit a straight path from old recipes.
    const pathOffsets = element('input');
    Object.assign(pathOffsets, {type: 'hidden', name: 'ring_path_offsets'});
    const bends = value => value ? String(value).split(',').map(Number) : [];
    group.append(pickerHost, pathOffsets);
    const inclination = number('ring_inclination_deg', 'Great-circle inclination (°)', 0, 0, 180, 'any');
    const node = number('ring_node_deg', 'Ascending node longitude (°)', 0, -180, 180, 'any');
    const phase = number('ring_globe_phase_deg', 'Seam position along the globe (°)', 0, -180, 180, 'any');
    const landMode = choice('ring_globe_land_mode', 'Coasts', [['exact', "The globe's own coasts"],
      ['adjusted', 'Sea re-levelled to the land share']]);
    const biomeSource = choice('ring_globe_biomes', 'Land biomes', [['no', 'Ring climate'], ['yes', 'From the source globe']]);
    const stretchNote = note();
    const detailNote = note();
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
      onPath: values => typed(pathOffsets, values),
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
      ['many', 'Many continents'], ['archipelago', 'Island chains'], ['isles', 'Scattered isles'],
      ['spine', 'Continental spine'], ['belt', 'Land belt with straits'], ['strait', 'Central strait'],
      ['braided', 'Braided ridges'], ['inland', 'Inland seas'], ['engineered', 'Engineered sectors']]);
    const landformHelp = {
      continental: 'Unequal continents curve along the belt, with islands off their headlands.',
      many: 'Sea passages divide broad shelves into several continents.',
      archipelago: 'Island groups follow a winding chain around the ring.',
      isles: 'Staggered island groups leave sea routes between them.',
      spine: 'A winding ridge rises in long stretches along the belt.',
      belt: 'Narrow straits cut across a long ribbon of land.',
      strait: 'A central waterway separates lands near the two rims.',
      braided: 'Two winding ridges cross and branch around the ring.',
      inland: 'Curved shores surround flooded basins within the land.',
      engineered: 'Straight sea lanes divide the floor into broad, built plates.',
    };
    for (const option of landform.options) {
      option.dataset.keepTitle = '';
      option.title = t(landformHelp[option.value]);
    }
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
      showInsetUnits();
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
    const varyLand = element('input');
    Object.assign(varyLand, {type: 'checkbox', checked: !source?.edit});
    field('vary_land', 'Vary the land', varyLand);
    const ringCandidateNote = note();
    ringCandidateNote.hidden = true;
    const applyDetailAllBtn = button('Use this detail for every ring', () => {
      if (!isSystem()) return;
      const tier = form.elements.detail.value;
      captureActiveRing();
      for (const ring of systemRings) {
        ring.detail = tier;
        ring.form.detail = tier;
      }
      steps.summarise();
      updateSystemCost();
    });
    applyDetailAllBtn.dataset.tip = 'Use this ring’s build detail for all rings in the system.';
    applyDetailAllBtn.classList.add('ring-wide');
    applyDetailAllBtn.hidden = true;
    group.append(applyDetailAllBtn);

    /* 5 · Build */
    section('Name and peoples', 'build');
    const name = field('name', 'Name', element('input'));
    name.maxLength = 120;
    choice('civilisation', 'Settlements', [['full', 'Generated towns'], ['authored', 'Only the places I place'],
      ['none', 'No peoples — a physical world']]);
    choice('realm_source', 'Realms', [['generated', 'Generated realms'], ['authored', 'Only the realms I draw']]);
    choice('generated_languages', 'Languages', [['yes', 'Generate languages'], ['no', 'None']]);
    choice('generated_lore', 'Suggested lore', [['suggestions', 'Suggest lore for me'], ['none', 'None: I bring my own lore']]);
    const systemCostNote = note('status');
    systemCostNote.classList.add('ring-system-cost');
    systemCostNote.hidden = true;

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
      lampOffset, lampSwing, greenhouse, trench, catchment, keel, ringPlaneNode,
      ...['craton_warp', 'max_orogeny_m', 'flat_wind_turn_deg'].map(key => brief.querySelector('[name=' + key + ']'))];

    // Ring-system state: when arrangement === 'system', each ring keeps its own
    // snapshot of the existing per-ring controls so no controls are forked.
    const isSystem = () => arrangement.value === 'system';
    let systemRings = [];
    let activeRingIndex = 0;
    let loadingRing = false;
    let costRevision = 0;

    // Capture the clean single-ring defaults once before any preset runs.
    const baseRingDefaults = {};
    for (const key of RING_FORM_KEYS) {
      if (form.elements[key]) baseRingDefaults[key] = form.elements[key].value;
    }

    function snapshotFromTemplate(template, index, fromPreset = true) {
      const settings = template.settings || {};
      const values = {...baseRingDefaults, recipe: 'custom'};
      for (const [key, val] of Object.entries(settings)) {
        if (key === 'generated_languages' || key === 'ring_spill_mountains') values[key] = val ? 'yes' : 'no';
        else if (key === 'ring_globe_biomes') values[key] = val ? 'yes' : 'no';
        else if (key === 'trench_depth_m') values[key] = String(-Number(val));
        else if (key === 'ring_daylight' && ![0.25, 0.5, 0.75, 1].includes(Number(val))) {
          values.custom_daylight = String(val);
          values.ring_daylight = 'custom';
        } else if (key in values) {
          values[key] = String(val);
        }
      }
      const floor = Number(values.flat_width_km) || 12000;
      const rad = Number(settings.ring_radius_km) || 0;
      const per = Number(settings.ring_spin_hours) || 0;
      values.physics = rad || per ? 'override' : 'linked';
      values.scale = rad === AU_KM && floor === SCALES.au.flat_width_km ? 'au'
        : floor < 500 ? 'habitat' : floor >= 30000 ? 'huge' : 'ring';
      if (template.detail) values.detail = template.detail;
      if (template.seed != null) values.seed = String(template.seed);
      const rawName = template.name ? (fromPreset ? t(template.name) : template.name) : t('Ring {number}', {number: index + 1});
      return {
        id: template.id || `ring-${index + 1}`,
        name: rawName,
        role: template.role || (index === 0 ? 'primary' : 'outer'),
        tilt_deg: Number(template.tilt_deg ?? template.plane?.tilt_deg ?? 0) || 0,
        node_deg: Number(template.node_deg ?? template.plane?.node_deg ?? 0) || 0,
        precession_k: Number(template.precession_k ?? template.plane?.precession_k ?? 0) || 0,
        spin: {radius: rad, period: per},
        catchmentKm2: settings.river_threshold_km2 ?? DEFAULT_CATCHMENT_KM2,
        chosen: null,
        detail: values.detail || 'sketch',
        form: values,
      };
    }

    function resizeSystemRings(count, presetKey = systemPreset.value) {
      const target = Math.max(2, Math.min(5, Number(count) || 3));
      const templates = SYSTEM_PRESETS[presetKey] || SYSTEM_PRESETS.coplanar;
      if (!systemRings.length) {
        systemRings = templates.slice(0, target).map((tpl, idx) => snapshotFromTemplate(tpl, idx));
      }
      while (systemRings.length < target) {
        const idx = systemRings.length;
        const tpl = templates[idx];
        if (tpl) {
          systemRings.push(snapshotFromTemplate(tpl, idx));
        } else {
          const prev = systemRings[idx - 1];
          const prevLen = Number(prev.form.flat_width_km) || 18000;
          const nextLen = Math.min(40000, Math.round(prevLen * 1.25));
          const nextW = Math.min(Number(prev.form.flat_height_km) || 2000, nextLen / 2);
          const nextIrr = Math.max(700, (Number(prev.form.stellar_irradiance_wm2) || 825) - 40);
          systemRings.push(snapshotFromTemplate({
            id: `ring-${idx + 1}`,
            name: t('Outer Ring {number}', {number: idx + 1}),
            role: 'outer',
            tilt_deg: presetKey === 'coplanar' ? 0 : Math.min(60, idx * 10),
            node_deg: presetKey === 'coplanar' ? 0 : ((idx * 60 + 180) % 360 - 180),
            precession_k: 0,
            settings: {
              flat_width_km: nextLen,
              flat_height_km: nextW,
              ring_light_source: prev.form.ring_light_source || 'central',
              stellar_irradiance_wm2: nextIrr,
              ring_landform: 'archipelago',
              target_land_fraction: 0.28,
            },
          }, idx));
        }
      }
      if (systemRings.length > target) {
        systemRings.length = target;
      }
      if (!systemRings.some(r => r.role === 'primary')) systemRings[0].role = 'primary';
      activeRingIndex = Math.min(activeRingIndex, systemRings.length - 1);
    }

    function applySystemPreset(presetKey, count = null) {
      const templates = SYSTEM_PRESETS[presetKey];
      if (!templates) return;
      const target = count ?? templates.length;
      systemRings = templates.slice(0, Math.min(templates.length, target))
        .map((tpl, idx) => snapshotFromTemplate(tpl, idx));
      resizeSystemRings(target, presetKey);
      systemCount.value = String(systemRings.length);
      systemPrecession.value = presetKey === 'crossed' ? 'yes' : 'no';
      activeRingIndex = Math.max(0, systemRings.findIndex(r => r.role === 'primary'));
      loadRingIntoForm(activeRingIndex);
      renderRingBar();
    }

    function captureActiveRing() {
      if (!isSystem() || loadingRing || !systemRings[activeRingIndex]) return;
      const ring = systemRings[activeRingIndex];
      ring.name = ringMemberName.value.trim() || ring.name || t('Ring {number}', {number: activeRingIndex + 1});
      ring.role = ringMemberRole.value || 'primary';
      ring.tilt_deg = Number.isFinite(ringPlaneTilt.valueAsNumber) ? ringPlaneTilt.valueAsNumber : 0;
      ring.node_deg = Number.isFinite(ringPlaneNode.valueAsNumber) ? ringPlaneNode.valueAsNumber : 0;
      ring.spin = {radius: spin.radius, period: spin.period};
      ring.catchmentKm2 = catchmentKm2;
      ring.chosen = chosen;
      ring.detail = form.elements.detail.value || 'sketch';
      for (const key of RING_FORM_KEYS) {
        if (form.elements[key]) ring.form[key] = form.elements[key].value;
      }
    }

    function loadRingIntoForm(index) {
      const ring = systemRings[index];
      if (!ring) return;
      loadingRing = true;
      try {
        ringMemberName.value = ring.name;
        ringMemberRole.value = ring.role || 'primary';
        ringPlaneTilt.value = String(ring.tilt_deg || 0);
        ringPlaneNode.value = String(ring.node_deg || 0);
        spin.radius = ring.spin?.radius || 0;
        spin.period = ring.spin?.period || 0;
        catchmentKm2 = ring.catchmentKm2 ?? DEFAULT_CATCHMENT_KM2;
        if (catchmentSystem) showCatchmentUnits();
        if (ring.form.ring_globe && !Array.from(globe.options).some(option => option.value === ring.form.ring_globe)) {
          globe.add(new Option(ring.form.ring_globe, ring.form.ring_globe));
        }
        for (const key of RING_FORM_KEYS) {
          const control = form.elements[key];
          if (!control || ring.form[key] == null) continue;
          control.value = String(ring.form[key]);
          if (control.type === 'number' && control.step !== '1' && ![trench, catchment, greenhouse, keel].includes(control)) {
            control.step = globalThis.AtlasFormatting?.decimalStep(control.value, control.min) ?? 'any';
          }
        }
        if (insetSystem) showInsetUnits();
        chosen = ring.chosen || null;
      } finally {
        loadingRing = false;
      }
    }

    function renderRingBar() {
      if (!isSystem()) return;
      // A refresh can run during keyboard activation. Keep the surviving
      // buttons in place so their focus and hover state survive it too.
      while (ringBarButtons.children.length > systemRings.length) ringBarButtons.lastElementChild.remove();
      systemRings.forEach((ring, idx) => {
        let tab = ringBarButtons.children[idx];
        if (!tab) {
          tab = element('button');
          tab.type = 'button';
          tab.className = 'btn btn-ghost btn-sm ring-system-tab';
          tab.dataset.ringIndex = String(idx);
          tab.addEventListener('click', () => {
            if (idx === activeRingIndex) return;
            captureActiveRing();
            systemRings[activeRingIndex].search = workshop.snapshot();
            activeRingIndex = idx;
            loadRingIntoForm(idx);
            workshop.restore(systemRings[idx].search);
            chosen = systemRings[idx].chosen || null;
            refresh();
          });
          ringBarButtons.append(tab);
        }
        tab.dataset.tip = t('Edit the settings and candidate terrain for {name} in this ring system.', {name: ring.name});
        tab.setAttribute('aria-pressed', String(idx === activeRingIndex));
        const roleWord = ROLE_LABELS[ring.role] ? ` · ${t(ROLE_LABELS[ring.role])}` : '';
        tab.textContent = `${idx + 1}. ${ring.name}${roleWord}`;
      });
    }

    function ringStageSummary(ring) {
      const len = Number(ring.form?.flat_width_km) || 12000;
      const w = Number(ring.form?.flat_height_km) || 2000;
      const r = ring.form?.physics === 'override' && ring.spin?.radius > 0 ? ring.spin.radius : len / (2 * Math.PI);
      const fieldOn = ring.form?.ring_air_holder === 'field';
      const rimM = fieldOn ? 0 : (Number(ring.form?.ring_rim_height_m) || 0);
      return {
        name: ring.name,
        role: ring.role,
        radius_km: r,
        width_km: w,
        rim_km: rimM / 1000,
        tilt_deg: ring.tilt_deg || 0,
        node_deg: ring.node_deg || 0,
      };
    }

    async function updateSystemCost() {
      if ((!isSystem() && !paired()) || !dialog.open) {
        systemCostNote.hidden = true;
        return;
      }
      const version = ++costRevision;
      systemCostNote.hidden = false;
      systemCostNote.dataset.warning = '';
      systemCostNote.textContent = t('Estimating system build time and memory…');
      try {
        const body = payload();
        const response = await fetch('/api/flat-world/build', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...body, estimate_only: true}),
        });
        const result = await response.json().catch(() => ({}));
        if (version !== costRevision || (!isSystem() && !paired())) return;
        const cost = result.cost;
        if (!cost) {
          systemCostNote.textContent = window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
            || result.error || '';
          return;
        }
        const msg = cost.fits === false
          ? (window.AtlasJobCosts?.text(cost, 'error') || cost.error)
          : (window.AtlasJobCosts?.text(cost, 'text') || cost.text);
        systemCostNote.textContent = msg;
        systemCostNote.dataset.warning = cost.fits === false ? 'cost' : '';
      } catch {
        if (version === costRevision) systemCostNote.textContent = '';
      }
    }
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
      const sysMode = isSystem();
      planetGroup.disabled = planetGroup.hidden = !paired();
      homeRadius.parentElement.hidden = !paired() || !advanced;
      homeTilt.parentElement.hidden = !paired() || !advanced;
      const planetR = Math.max(800, Number(homeRadius.valueAsNumber) || 6371);
      const planetG = 9.80665;
      const outsideMaxR = Math.floor(planetR * Math.sqrt(planetG / 0.5));
      orbitRadius.min = String(Math.ceil(planetR + 1));
      orbitRadius.max = mode.value === 'outside' ? String(outsideMaxR) : '1000000';
      if (paired()) {
        if (changed === arrangement && !source?.ring_system?.planet) {
          flux.value = String(EARTH_WM2);
          width.value = '1000';
          if (!pairedRadiusEdited) {
            const defR = mode.value === 'outside' ? planetR + 300 : (DEFAULT_PAIRED_RADIUS[mode.value] || 10000);
            orbitRadius.value = String(Math.max(Math.ceil(planetR + 1), defR));
          }
        }
        if (changed === mode && !pairedRadiusEdited) {
          const defR = mode.value === 'outside' ? planetR + 300 : (DEFAULT_PAIRED_RADIUS[mode.value] || 10000);
          orbitRadius.value = String(Math.max(Math.ceil(planetR + 1), defR));
        }
        if (changed === fate) {
          if (fate.value === 'ruined') {
            mode.value = 'orbit';
            orbitRadius.max = '1000000';
            if (!pairedRadiusEdited) orbitRadius.value = String(Math.max(Math.ceil(planetR + 1), 16000));
            width.value = '1400';
            sharedStory.value = 'yes';
            if (!pairRingName.value.trim()) pairRingName.value = t('Hubris ring');
          } else if (fate.value === 'recovering') {
            mode.value = 'inside';
            orbitRadius.max = '1000000';
            if (!pairedRadiusEdited) orbitRadius.value = String(Math.max(Math.ceil(planetR + 1), 24000));
            width.value = '1600';
            sharedStory.value = 'yes';
            if (!pairRingName.value.trim()) pairRingName.value = t('Backup colony ring');
          }
        }
        if (Number.isFinite(orbitRadius.valueAsNumber)) {
          if (orbitRadius.valueAsNumber <= planetR) orbitRadius.value = String(Math.ceil(planetR + 300));
          if (mode.value === 'outside' && orbitRadius.valueAsNumber > outsideMaxR) orbitRadius.value = String(outsideMaxR);
        }
        light.value = 'orbital';
        circumference.value = String(Math.min(40000, 2 * Math.PI * orbitRadius.valueAsNumber));
      }
      for (const input of [scale, physics, radiusInput, periodInput, rpm, speed]) {
        input.disabled = paired();
        if (paired()) input.parentElement.hidden = true;
        else if (!advancedFields.includes(input)) input.parentElement.hidden = false;
      }
      circumference.readOnly = paired();
      circumference.parentElement.hidden = paired();
      light.disabled = paired();
      const localGravity = planetG * (planetR / Math.max(planetR + 1, orbitRadius.valueAsNumber || 10000)) ** 2;
      if (paired() && mode.value === 'outside') gravity.value = String(Number(localGravity.toPrecision(5)));
      gravity.readOnly = paired() && mode.value === 'outside';
      if (paired() && changed === mode && mode.value !== 'outside') gravity.value = '9.80665';
      for (const control of [systemPreset, systemCount, sharedStory, systemEclipses, systemPrecession,
        systemSyzygyDays, ringMemberName, ringMemberRole, ringPlaneTilt, ringPlaneNode]) {
        control.disabled = !sysMode;
      }
      systemPreset.parentElement.hidden = !sysMode;
      systemCount.parentElement.hidden = !sysMode;
      sharedStory.disabled = sharedStory.parentElement.hidden = !sysMode && !paired();
      sharedStoryNote.hidden = !sysMode && !paired();
      sharedStoryNote.textContent = paired()
        ? t('One history across planet and ring: peoples span both bodies with tether or shuttle routes, shared lore and Chronicle.')
        : t('One history across the system: peoples can span rings, with inter-ring trade, travel routes, shared lore and Chronicle.');
      systemEclipses.parentElement.hidden = !sysMode;
      systemPrecession.parentElement.hidden = !sysMode;
      systemSyzygyDays.parentElement.hidden = !sysMode;
      ringBar.hidden = !sysMode;
      activeRingGroup.hidden = !sysMode;
      ringPlaneNode.parentElement.hidden = !sysMode || !advanced;
      starNote.hidden = !sysMode && !paired();
      starNote.textContent = paired()
        ? t('Planet and ring orbit this shared star. Earth orbit (1,361 W/m²) keeps both bodies temperate.')
        : t('All rings in this system share this star. Incident light and climate can still vary per ring.');
      ringCandidateNote.hidden = !sysMode;
      applyDetailAllBtn.hidden = !sysMode;
      systemCostNote.hidden = !sysMode && !paired();
      if (sysMode) {
        ringCandidateNote.textContent = t('Previewing {name}. Detail and seed apply to this ring.', {
          name: ringMemberName.value.trim() || systemRings[activeRingIndex]?.name || '',
        });
      }
      const nameLabel = name.parentElement?.firstElementChild;
      if (nameLabel) nameLabel.textContent = t(sysMode || paired() ? 'System name' : 'Name');
      if (!source?.edit) submit.textContent = t(paired() ? 'Build planet + ring' : sysMode ? 'Build ring system' : 'Build ringworld');
      const summaryHeading = document.getElementById(dialogId + '-summary');
      if (summaryHeading) summaryHeading.textContent = t(paired() ? 'Your planet + ring' : sysMode ? 'Your ring system' : 'Your ring');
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
      if (paired()) radius = orbitRadius.valueAsNumber;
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
      if (paired() && mode.value === 'outside') hours = 24;
      if (paired() && mode.value === 'orbit') hours = tau * Math.sqrt(radius * 1000 / localGravity) / 3600;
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
      insetKm.disabled = inset.disabled = !field;
      inset.parentElement.hidden = !field;
      if (insetSystem) inset.max = String(insetShown(FIELD_INSET_SHARE * (width.valueAsNumber || 0)));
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
      // The candidates read the saved cells; the build the belt at the ring's own detail (RD49).
      detailNote.hidden = !globe.value;
      detailNote.textContent = detailNote.hidden ? '' : t('Candidates are a quick preview from the globe’s saved cells. Building reads the globe again at the ring’s own detail along the belt, so coasts come out finer.');
      pickerHost.hidden = !globe.value || !picker;
      pickerHost.parentElement?.classList.toggle('picking', !pickerHost.hidden);
      // A wrapped globe's saved node also shifts its seam.
      const fold = picker?.update({offsets: globe.value && !wrapped ? bends(pathOffsets.value) : [], globe: globe.value, mode: globeMode.value, inclination: inclination.valueAsNumber,
        node: wrapped ? saved.ring_node_deg || 0 : node.valueAsNumber, phase: phase.valueAsNumber,
        width: width.valueAsNumber, length: circumference.valueAsNumber});
      globe.setCustomValidity(globe.selectedOptions[0]?.disabled ? t('Choose a saved globe with terrain.') : fold || '');
      const description = t(landformHelp[landform.value]);
      landform.dataset.tip = description;
      landform.setAttribute('aria-description', description);
      const hint = landform.parentElement.querySelector('.planar-hint');
      if (hint) hint.textContent = description;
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
      let summary = '';
      if (paired() && Number.isFinite(hours) && radius > planetR) {
        const altKm = Math.max(0, radius - planetR);
        const angDeg = 2 * Math.asin(Math.min(1, planetR / radius)) * 180 / Math.PI;
        const eqEclH = Math.asin(Math.min(1, planetR / radius)) * hours / Math.PI;
        if (mode.value === 'outside') {
          const tethers = Math.abs(orbitTilt.valueAsNumber || 0) >= 1 ? 2 : 4;
          summary = t('Altitude {alt} km · planet gravity {g} m/s² ({ge} g) · co-rotating {hours} h day · {tethers} tethers', {
            alt: format(altKm), g: format(localGravity), ge: format(localGravity / 9.80665),
            hours: format(hours), tethers: figure(tethers),
          });
        } else if (mode.value === 'inside') {
          summary = t('Radius {radius} km · spin {hours} h ({speed} km/s) · planet {angle}° overhead · eclipse {ecl} h/day', {
            radius: format(radius), hours: format(hours), speed: format(tau * radius / (3600 * hours)),
            angle: format(angDeg), ecl: format(eqEclH),
          });
        } else {
          summary = t('Orbit {radius} km · period {hours} h · planet {angle}° in sky · eclipse {ecl} h/orbit', {
            radius: format(radius), hours: format(hours), angle: format(angDeg), ecl: format(eqEclH),
          });
        }
      } else {
        summary = Number.isFinite(hours) ? t('Radius {radius} km · spin period {hours} h', {
          radius: format(radius), hours: format(hours),
        }) : '';
        if (overridden && Number.isFinite(radius)) summary += ' · ' + mappedDimensions(radius);
        const acceleration = radius * 1000 * (tau / (hours * 3600)) ** 2;
        if (overridden && hours > 0 && radius > 0) {
          summary += ' · ' + t('Gravity from spin: {spin} m/s² · effective gravity: {gravity} m/s²', {
            spin: format(acceleration), gravity: format(gravity.valueAsNumber),
          });
        }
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
      const keelKm = keel.validity.valid ? keel.valueAsNumber : 0;
      const habitat = habitatPhysics({radius_km: radius, gravity: gravity.valueAsNumber, rim_m: crest, air_holder: air.value,
        speed_kms: tau * radius / (3600 * hours), keel_km: keelKm});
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
      if (paired() && mode.value === 'outside') {
        lines.push(t('Supported as an orbital-ring highway above the planet; gravity comes from the planet below, with elevator tethers to the equator.'));
      } else if (paired() && mode.value === 'orbit') {
        lines.push(t('Free-orbiting ring round the planet; local floor gravity is engineered independently of orbital speed.'));
      } else {
        lines.push(t('Floor material needed: {strength} MJ/kg ({material})', {
          strength: format(habitat.hoop_specific_strength_jkg / 1e6), material: t(MATERIAL_WORDS[habitat.material]),
        }));
        if (keelKm > 0) {
          lines.push(t('The {thickness} keel adds {share}% to the hoop load the floor carries.', {
            thickness: distance(keelKm), share: format(keelKm / FLOOR_STRUCTURE_KM * 100),
          }));
        }
      }
      if (light.value === 'central') lines.push(t('A ring round its own sun drifts off-centre without station-keeping thrusters.'));
      if (!paired() && overridden && (lore.value.trim() || Math.abs(radius * 1000 * (tau / (hours * 3600)) ** 2 - gravity.valueAsNumber) > 1e-6 * gravity.valueAsNumber)) {
        lines.push(t('Gravity is the author’s, not the spin’s alone; these readings use it.'));
      }
      engineering.textContent = Number.isFinite(habitat.hoop_specific_strength_jkg) ? lines.join(' · ') : '';
      engineering.dataset.warning = !field && habitat.air_warning ? 'air' : '';
      // The band and the section show what these numbers say, to scale.
      const daylight = form.elements.ring_daylight.value === 'custom' ? fraction.valueAsNumber
        : Number(form.elements.ring_daylight.value);
      const lamp = light.value === 'central' ? {offset_deg: lampOffset.valueAsNumber || 0, swing_deg: lampSwing.valueAsNumber || 0} : null;
      const eclipse = paired() && radius > planetR ? Math.asin(planetR / radius) / Math.PI : 0;
      globalThis.AtlasShapePreviews?.ringLight?.(stageHost, tau * radius, width.valueAsNumber,
        natural ? (mode.value === 'outside' ? .5 : .5 - eclipse) : (Number.isFinite(daylight) ? daylight : .5),
        natural || light.value === 'distributed' ? 1 : screens.valueAsNumber, natural);
      const floorLight = paired()
        ? pairedFloorSunlight({
          mode: mode.value, flux: flux.valueAsNumber, radius_km: radius,
          planet_radius_km: planetR, width_km: width.valueAsNumber,
          tilt_deg: orbitTilt.valueAsNumber || 0, axial_tilt_deg: homeTilt.valueAsNumber || 23.4,
        })
        : floorSunlight({light: light.value, flux: flux.valueAsNumber, daylight, radius_km: radius,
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
      if (offset) lightNote.textContent += ' ' + t('Greenhouse offset {offset}', {
        offset: units.format('temperature-delta-c', offset, {sign: true}),
      });
      lightNote.dataset.warning = frozen ? 'frozen' : near ? 'near' : '';
      const shown = [width.valueAsNumber, radius, rim.valueAsNumber, habitat.scale_height_km];
      if (sysMode && !loadingRing) {
        captureActiveRing();
        renderRingBar();
      }
      const systemStage = sysMode && systemRings.length >= 2
        ? {activeIndex: activeRingIndex, rings: systemRings.map(ringStageSummary)}
        : paired()
          ? {
            activeIndex: 0,
            planet: {
              name: home.value.trim() || t('Home world'),
              radius_km: planetR,
              habitat_mode: mode.value,
            },
            rings: [{
              name: pairRingName.value.trim() || t('Habitat'),
              role: 'primary',
              radius_km: radius,
              width_km: width.valueAsNumber,
              rim_km: crest / 1000,
              tilt_deg: orbitTilt.valueAsNumber || 0,
              node_deg: 0,
            }],
          }
          : null;
      if (stage && shown.every(value => Number.isFinite(value) && value >= 0) && radius > 0 && width.valueAsNumber > 0) {
        stage.update({width_km: width.valueAsNumber, radius_km: radius, rim_km: crest / 1000, field,
          keel_km: keelKm, inset_km: field && inset.checkValidity() ? Number(insetKm.value) || 0 : 0,
          holder: air.value, edge: edge.value, wear: field ? 'none' : wear.value,
          sectionChoices: [air.value === 'terraces' || dome ? air.selectedOptions[0].text : '',
            edge.value === 'natural' ? '' : edge.selectedOptions[0].text,
            field || wear.value === 'none' ? '' : wear.selectedOptions[0].text].filter(Boolean).join(' · '),
          air_km: habitat.scale_height_km, sea_share: (Number(form.elements.ring_rim_sea_percent.value) || 0) / 100,
          light: light.value, screens: screens.valueAsNumber || 1, daylight: Number.isFinite(daylight) ? daylight : 0.5,
          lamp, system: systemStage});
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
      if (isSystem() && systemRings.length >= 2) {
        const ringLines = systemRings.map(ring => {
          const geom = ringStageSummary(ring);
          const role = ROLE_LABELS[ring.role] ? ` (${t(ROLE_LABELS[ring.role])})` : '';
          const tier = t(DETAIL_LABELS[ring.detail] || 'Sketch');
          return t('{name}{role}: radius {radius}, width {width}, tilt {tilt}°, {detail}', {
            name: ring.name, role,
            radius: distance(geom.radius_km), width: distance(geom.width_km),
            tilt: figure(geom.tilt_deg, {maximumFractionDigits: 1}), detail: tier,
          });
        });
        return {
          size: [
            t('{count} rings ({preset})', {count: systemRings.length, preset: said(systemPreset)}),
            t('Story: {mode}', {mode: said(sharedStory)}),
            ...ringLines,
          ],
          light: [
            t('Shared star: {source}', {source: said(light)}),
            t('Syzygy every {days} days', {days: figure(systemSyzygyDays.valueAsNumber || 360)}),
            ...(systemEclipses.value === 'yes' ? [t('Eclipse bands from inner rings')] : []),
          ],
          terrain: systemRings.map(ring => {
            const globeId = ring.form?.ring_globe;
            if (globeId) {
              const label = Array.from(globe.options).find(opt => opt.value === globeId)?.textContent || globeId;
              return `${ring.name}: ${label}`;
            }
            const lfKey = ring.form?.ring_landform || 'continental';
            const lfLabel = Array.from(landform.options).find(opt => opt.value === lfKey)?.textContent || lfKey;
            const share = Math.round((Number(ring.form?.target_land_fraction) || 0.35) * 100);
            return `${ring.name}: ${lfLabel} · ${t('Land share {share}%', {share})}`;
          }),
          candidates: systemRings.map(ring => ring.chosen
            ? `${ring.name}: ${t('Selected seed {seed}', {seed: ring.chosen.seed})}`
            : ring.form?.seed ? `${ring.name}: ${t('Seed {seed}', {seed: ring.form.seed})}`
              : `${ring.name}: ${t('A new random seed')}`),
        };
      }
      const bent = globeMode.value !== 'full_wrap' && bends(pathOffsets.value).some(Boolean);
      const terrain = globe.value ? [said(globe), bent ? t('Bend belt') : said(globeMode), said(landMode), said(biomeSource)]
        : [said(landform), t('Land share {share}%', {share: Math.round(Number(form.elements.target_land_fraction.value) * 100)})];
      if (edge.value !== 'natural') terrain.push(said(edge));
      return {
        size: paired() ? [t('Planet + ring'), home.value.trim() || t('Home world'), pairRingName.value.trim() || t('Habitat'),
          said(homeLand), said(homeClimate), said(mode), said(fate),
          distance(orbitRadius.valueAsNumber), t('Belt width {width}', {width: distance(width.valueAsNumber)}),
          figure(orbitTilt.valueAsNumber) + '°', said(sharedStory)] : [said(scale), physics.value === 'override'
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
      steps: STEPS, edit: source?.edit, label: 'Ringworld steps', summaryTitle: 'Your ring', rows,
      onStep: stepId => {
        updateStrip();
        if (stepId === 'build' && (isSystem() || paired())) updateSystemCost();
      },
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
      const body = singleRingPayload();
      if (chosen) body.seed = chosen.seed;
      setStrip(body);
    }
    dialog.addEventListener('close', () => setStrip(null));

    function singleRingPayload() {
      const {name, seed, detail, vary_land: _varyLand, custom_daylight, recipe, scale: _scale, count, controls, brightness, physics,
        radius, period, rpm, speed, ring_globe_biomes, trench_depth_m, river_threshold_km2, atmospheric_greenhouse_c,
        habitat_mode, home_name, ring_pair_name, home_thesis, home_land, home_climate, home_fate,
        orbit_radius, orbit_tilt, home_radius_km, home_axial_tilt_deg,
        ring_arrangement, system_preset, system_ring_count, shared_story: _sharedStory,
        system_eclipses: _sysEclipses, system_precession: _sysPrecession, system_syzygy_days: _sysSyz,
        edit_shared_story, edit_system_eclipses, edit_system_precession, edit_syzygy_days,
        edit_ring_plane_tilt_deg, edit_ring_plane_node_deg,
        ring_member_name, ring_member_role, ring_plane_tilt_deg, ring_plane_node_deg, ring_path_offsets,
        ring_field_inset: _insetShown, ...settings}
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
      const offsets = bends(ring_path_offsets);
      if (globe.value && globeMode.value !== 'full_wrap' && offsets.some(Boolean)) variantSettings.ring_path_offsets = offsets;
      else delete variantSettings.ring_path_offsets;
      if (paired()) Object.assign(variantSettings, {ring_radius_km: orbitRadius.valueAsNumber,
        ring_light_source: 'orbital', flat_width_km: circumference.valueAsNumber});
      if (!globe.value && chosen?.land_settings && landform.value === 'continental') {
        variantSettings.ring_sectors = Number(sectors.value);
        variantSettings.ring_pattern_strength = Number(strength.value);
      }
      if (!variantSettings.ring_keel_thickness_km) delete variantSettings.ring_keel_thickness_km;
      if (edge.value === 'natural') delete variantSettings.ring_edge_treatment;
      if (wear.disabled || wear.value === 'none') delete variantSettings.ring_wall_wear;
      if (air.value !== 'field' || !variantSettings.ring_field_inset_km) delete variantSettings.ring_field_inset_km;
      if (ring_globe_biomes === 'yes') variantSettings.ring_globe_biomes = true;
      else delete variantSettings.ring_globe_biomes;
      const out = {kind: 'ringworld', name, detail, settings: variantSettings, seed: resolvedSeed};
      if (isSystemEdit) {
        out.ring_system_edits = {
          shared_story: edit_shared_story === 'yes',
          clock: {
            syzygy_days: Number(edit_syzygy_days) || 360,
            precession_enabled: edit_system_precession === 'yes',
            eclipses_enabled: edit_system_eclipses !== 'no',
          },
          plane: {
            tilt_deg: Number(edit_ring_plane_tilt_deg) || 0,
            node_deg: Number(edit_ring_plane_node_deg) || 0,
          },
        };
      }
      if (isSystemEdit && source.ring_system.planet) {
        out.ring_system_edits = {shared_story: edit_shared_story === 'yes'};
      }
      return out;
    }

    function snapshotToPayload(ring) {
      const f = {...baseRingDefaults, ...(ring.form || {})};
      const ringSettings = {};
      const stringKeys = new Set([
        'generated_lore', 'civilisation', 'realm_source', 'rotation_direction', 'ring_landform',
        'ring_globe', 'ring_light_source', 'ring_physics_note', 'ring_air_holder',
        'ring_globe_mode', 'ring_globe_land_mode', 'ring_edge_treatment', 'ring_wall_wear',
      ]);
      const skip = new Set([
        'scale', 'recipe', 'physics', 'brightness', 'custom_daylight', 'detail', 'seed',
        'ring_globe_biomes', 'ring_path_offsets', 'trench_depth_m', 'atmospheric_greenhouse_c',
      ]);
      const fieldAir = f.ring_air_holder === 'field';
      const naturalLight = f.ring_light_source === 'orbital';
      const hasGlobe = Boolean(f.ring_globe);
      const wrappedGlobe = f.ring_globe_mode === 'full_wrap';
      const offsets = bends(f.ring_path_offsets);
      if (hasGlobe && !wrappedGlobe && offsets.some(Boolean)) ringSettings.ring_path_offsets = offsets;
      for (const key of RING_FORM_KEYS) {
        if (skip.has(key) || f[key] == null) continue;
        if (fieldAir && ['ring_rim_height_m', 'ring_spill_mountains', 'ring_wall_wear'].includes(key)) continue;
        if (!fieldAir && key === 'ring_field_inset_km') continue;
        if (naturalLight && ['ring_daylight', 'day_length_hours', 'ring_screens'].includes(key)) continue;
        if (f.ring_light_source !== 'central' && ['ring_lamp_offset_deg', 'ring_lamp_swing_deg'].includes(key)) continue;
        if (!hasGlobe && ['ring_globe_mode', 'ring_inclination_deg', 'ring_node_deg', 'ring_globe_phase_deg', 'ring_globe_land_mode'].includes(key)) continue;
        if (hasGlobe && ['ring_landform', 'ring_sectors', 'ring_pattern_strength'].includes(key)) continue;
        if (hasGlobe && ['max_orogeny_m', 'craton_warp'].includes(key)) continue;
        if (hasGlobe && key === 'target_land_fraction' && f.ring_globe_land_mode !== 'adjusted') continue;
        if (hasGlobe && wrappedGlobe && ['ring_inclination_deg', 'ring_node_deg'].includes(key)) continue;
        if (!hasGlobe && !ring.chosen?.land_settings && f.ring_landform === 'continental' && ['ring_sectors', 'ring_pattern_strength'].includes(key)) continue;
        if (!naturalLight && f.ring_daylight === '1' && key === 'ring_screens') continue;
        const raw = key === 'ring_daylight' && f.ring_daylight === 'custom' ? f.custom_daylight : f[key];
        if (key === 'generated_languages' || key === 'ring_spill_mountains') ringSettings[key] = raw === 'yes';
        else if (stringKeys.has(key)) ringSettings[key] = String(raw);
        else ringSettings[key] = Number(raw);
      }
      if (f.physics === 'override') {
        ringSettings.ring_spin_hours = ring.spin?.period || 0;
        ringSettings.ring_radius_km = ring.spin?.radius || 0;
      } else {
        ringSettings.ring_physics_note = '';
      }
      const trenchDepth = -Number(f.trench_depth_m);
      if (!hasGlobe && Number.isFinite(trenchDepth) && trenchDepth !== DEFAULT_TRENCH_M) ringSettings.trench_depth_m = trenchDepth;
      if ((ring.catchmentKm2 ?? DEFAULT_CATCHMENT_KM2) !== DEFAULT_CATCHMENT_KM2) ringSettings.river_threshold_km2 = ring.catchmentKm2;
      if (Number(f.atmospheric_greenhouse_c)) ringSettings.atmospheric_greenhouse_c = Number(f.atmospheric_greenhouse_c);
      if (!ringSettings.ring_keel_thickness_km) delete ringSettings.ring_keel_thickness_km;
      if (f.ring_edge_treatment === 'natural') delete ringSettings.ring_edge_treatment;
      if (fieldAir || f.ring_wall_wear === 'none') delete ringSettings.ring_wall_wear;
      if (!ringSettings.ring_field_inset_km) delete ringSettings.ring_field_inset_km;
      if (hasGlobe && f.ring_globe_biomes === 'yes') ringSettings.ring_globe_biomes = true;
      const seedVal = ring.chosen?.seed ?? (f.seed === '' || f.seed == null ? undefined : Number(f.seed));
      return {detail: ring.detail || f.detail || 'sketch', seed: seedVal, settings: ringSettings};
    }

    function payload() {
      if (paired()) {
        const ring = singleRingPayload();
        const baseBrief = source?.ring_system?.planet?.brief || {};
        const climateChoice = homeClimate.value || 'auto';
        const climate = {
          ...(baseBrief.climate || {}),
          temperature: climateChoice === 'cold' || climateChoice === 'warm' ? climateChoice : 'auto',
          wetness: climateChoice === 'arid' || climateChoice === 'lush' ? climateChoice : 'auto',
        };
        const planetR = Math.max(800, Number(homeRadius.valueAsNumber) || 6371);
        const planetTilt = Number.isFinite(homeTilt.valueAsNumber) ? homeTilt.valueAsNumber : 23.4;
        return {
          kind: 'ring_system',
          system_mode: 'planet_ring',
          habitat_mode: mode.value,
          lang: document.documentElement.lang,
          name: ring.name,
          seed: ring.seed,
          detail: ring.detail,
          shared_story: sharedStory.value === 'yes',
          star: {light_source: 'orbital', stellar_irradiance_wm2: Number(flux.value) || EARTH_WM2},
          planet: {
            name: home.value.trim() || t('Home world'),
            home_fate: fate.value,
            radius_km: planetR,
            gravity: 9.80665,
            day_length_hours: 24,
            axial_tilt_deg: planetTilt,
            brief: {
              ...baseBrief,
              thesis: homeBrief.value,
              topology: {...(baseBrief.topology || {}), archetype: homeLand.value},
              climate,
            },
          },
          rings: [{
            id: 'ring-1',
            name: pairRingName.value.trim() || t('Habitat'),
            role: 'primary',
            settings: ring.settings,
            seed: chosen?.seed ?? ring.seed,
            radius_km: orbitRadius.valueAsNumber,
            width_km: width.valueAsNumber,
            tilt_deg: orbitTilt.valueAsNumber,
          }],
        };
      }
      if (!isSystem()) return singleRingPayload();
      captureActiveRing();
      const ringsOut = systemRings.map(ring => {
        const built = snapshotToPayload(ring);
        const ringSettings = {...built.settings, ring_light_source: light.value};
        return {
          id: ring.id,
          name: ring.name,
          role: ring.role,
          plane: {tilt_deg: ring.tilt_deg || 0, node_deg: ring.node_deg || 0, precession_k: ring.precession_k || 0},
          detail: built.detail,
          seed: built.seed,
          settings: ringSettings,
        };
      });
      const primaryRing = ringsOut.find(r => r.role === 'primary') || ringsOut[0];
      const primaryFlux = Number(primaryRing.settings.stellar_irradiance_wm2)
        || (light.value === 'orbital' ? DEFAULT_ORBIT_WM2 : 825);
      return {
        kind: 'ring_system',
        name: name.value,
        preset: systemPreset.value,
        detail: primaryRing.detail,
        star: {light_source: light.value, stellar_irradiance_wm2: primaryFlux, star_type: 'g'},
        clock: {
          syzygy_days: Number(systemSyzygyDays.valueAsNumber) || 360,
          precession_enabled: systemPrecession.value === 'yes',
          eclipses_enabled: systemEclipses.value === 'yes',
        },
        shared_story: sharedStory.value === 'yes',
        primary_ring_id: primaryRing.id,
        rings: ringsOut,
      };
    }

    // A candidate from a "Vary the land" search carries its land settings
    // into the build (world/ringworld.py vary_land): the form shows them,
    // and a ring system keeps them with the ring that chose it.
    function applyCandidateLand(candidate) {
      if (!candidate.land_settings) return;
      for (const [key, value] of Object.entries(candidate.land_settings)) {
        const control = form.elements[key];
        control.value = String(value);
        if (control.type === 'number' && control.step !== '1') {
          control.step = globalThis.AtlasFormatting?.decimalStep(control.value, control.min) ?? 'any';
        }
      }
      recipe.value = 'custom';
      if (isSystem()) systemPreset.value = 'custom';
      refresh();
      captureActiveRing();
    }

    const status = element('p');
    status.className = 'ring-steps-status';
    const workshop = window.AtlasPlanarWorkshop.attach({edit: source?.edit, ring: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload,
      shapeBand: () => paired() ? 'ring-1' : systemRings[activeRingIndex]?.id,
      candidatePayload: singleRingPayload, varyLand, onSelect: applyCandidateLand, onRender: ({selected, candidates}) => {
        // The band wears the chosen candidate, or the first one found.
        chosen = selected;
        if (isSystem() && systemRings[activeRingIndex]) systemRings[activeRingIndex].chosen = selected;
        updateStrip();
        stage?.setPicture((selected || candidates[0])?.image || null);
        steps.summarise();
      }});
    varyLand.title = varyLand.getAttribute('aria-description');
    steps.adopt(status);
    brief.addEventListener('input', event => {
      if (event.target === arrangement) {
        if (isSystem()) {
          if (!systemRings.length) applySystemPreset(systemPreset.value === 'custom' ? 'coplanar' : systemPreset.value);
          else {
            loadRingIntoForm(activeRingIndex);
            renderRingBar();
          }
        }
        refresh(event.target);
        workshop.reset();
        return;
      }
      if (event.target === systemPreset && isSystem() && SYSTEM_PRESETS[systemPreset.value]) {
        applySystemPreset(systemPreset.value);
        refresh(event.target);
        workshop.reset();
        return;
      }
      if (event.target === systemCount && isSystem()) {
        captureActiveRing();
        const previous = systemRings[activeRingIndex];
        resizeSystemRings(Number(systemCount.value), systemPreset.value);
        loadRingIntoForm(activeRingIndex);
        if (systemRings[activeRingIndex] !== previous) {
          workshop.restore(systemRings[activeRingIndex].search);
        }
        refresh(event.target);
        return;
      }
      if (isSystem() && event.target === light) {
        const nextSource = light.value;
        for (const ring of systemRings) ring.form.ring_light_source = nextSource;
      }
      if (isSystem() && ['civilisation', 'realm_source', 'generated_languages', 'generated_lore'].includes(event.target.name)) {
        const key = event.target.name;
        const val = event.target.value;
        for (const ring of systemRings) ring.form[key] = val;
      }
      if (isSystem() && ['ring_member_name', 'ring_member_role', 'ring_plane_tilt_deg', 'ring_plane_node_deg',
        'flat_width_km', 'flat_height_km', 'ring_landform', 'target_land_fraction'].includes(event.target.name)) {
        if (systemPreset.value !== 'custom') systemPreset.value = 'custom';
      }
      if (event.target === orbitRadius && paired()) pairedRadiusEdited = true;
      if (event.target === catchment) catchmentKm2 = units.areaKm2(catchment.value, catchmentSystem);
      if (event.target === inset) {
        const km = inset.value === '' ? 0 : inset.valueAsNumber / units.convert('distance-km', 1, insetSystem);
        insetKm.value = String(Number.isFinite(km) ? Number(km.toFixed(6)) : 0);
      }
      if (event.target === recipe && recipes[recipe.value]) {
        for (const [key, value] of Object.entries(recipes[recipe.value])) form.elements[key].value = value;
      } else if (event.target.name in recipes.garden) recipe.value = 'custom';
      refresh(event.target);
      if (form.dataset.step === 'build' && (isSystem() || paired())) updateSystemCost();
      if (['controls', 'physics', 'ring_physics_note', 'brightness', 'ring_light_source', 'period', 'rpm', 'speed', 'name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'gravity', 'rotation_direction', 'ring_daylight', 'ring_screens', 'custom_daylight',
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg', 'ring_transit_kmh',
        'ring_lamp_offset_deg', 'ring_lamp_swing_deg', 'ring_keel_thickness_km',
        'shared_story', 'system_eclipses', 'system_precession', 'system_syzygy_days',
        'edit_shared_story', 'edit_system_eclipses', 'edit_system_precession', 'edit_syzygy_days',
        'edit_ring_plane_tilt_deg', 'edit_ring_plane_node_deg',
        'home_name', 'ring_pair_name', 'home_thesis', 'home_land', 'home_climate', 'home_fate', 'home_radius_km', 'home_axial_tilt_deg',
        'habitat_mode', 'orbit_tilt',
        'ring_member_name', 'ring_member_role', 'ring_plane_tilt_deg', 'ring_plane_node_deg'].includes(event.target.name)) return;
      workshop.reset();
    });
    if (source) dialog.addEventListener('close', () => dialog.remove(), {once: true});
    if (source?.ring_system?.rings?.length >= 2 && !source?.edit) {
      arrangement.value = 'system';
      systemPreset.value = SYSTEM_PRESETS[source.ring_system.preset] ? source.ring_system.preset : 'custom';
      sharedStory.value = source.ring_system.shared_story ? 'yes' : 'no';
      const srcClock = source.ring_system.clock || {};
      systemEclipses.value = srcClock.eclipses_enabled === false ? 'no' : 'yes';
      systemPrecession.value = srcClock.precession_enabled ? 'yes' : 'no';
      systemSyzygyDays.value = String(Number(srcClock.syzygy_days) || 360);
      systemRings = source.ring_system.rings.map((ring, idx) => snapshotFromTemplate(ring, idx, false));
      systemCount.value = String(systemRings.length);
      activeRingIndex = Math.max(0, systemRings.findIndex(r => r.id === source.ring_system.active_ring_id));
      name.value = source.ring_system.name || '';
      loadRingIntoForm(activeRingIndex);
      renderRingBar();
    } else if (source) {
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
    if (requestedArrangement) arrangement.value = requestedArrangement;
    if (source?.ring_system?.planet && !source.edit) {
      const system = source.ring_system;
      arrangement.value = 'planet_ring';
      name.value = system.name;
      mode.value = system.habitat_mode;
      home.value = system.planet.name;
      pairRingName.value = system.rings?.[0]?.name || '';
      homeBrief.value = system.planet.brief?.thesis || '';
      homeLand.value = system.planet.brief?.topology?.archetype || 'balanced';
      const srcClim = system.planet.brief?.climate || {};
      homeClimate.value = srcClim.temperature && srcClim.temperature !== 'auto'
        ? srcClim.temperature : (srcClim.wetness && srcClim.wetness !== 'auto' ? srcClim.wetness : 'auto');
      fate.value = system.planet.home_fate || '';
      homeRadius.value = String(system.planet.radius_km || 6371);
      homeTilt.value = String(system.planet.axial_tilt_deg ?? 23.4);
      orbitRadius.value = String(system.rings[0].radius_km);
      pairedRadiusEdited = true;
      orbitTilt.value = String(system.rings[0].plane?.tilt_deg || 0);
      sharedStory.value = system.shared_story ? 'yes' : 'no';
    }
    steps.goTo('size', {focus: false});
    refresh(requestedArrangement ? arrangement : null);
    dialog.showModal();
    function refreshSources() {
      showCatchmentUnits();
      showInsetUnits();
      unitObserver.observe(document.documentElement, {attributes: true, attributeFilter: ['data-unit-system']});
      listGlobes();
    }
    dialog.addEventListener('refresh-globes', refreshSources);
    refreshSources();
  }
  window.AtlasRingworldCreate = Object.freeze({open, physics: habitatPhysics, presets: SYSTEM_PRESETS});
})();

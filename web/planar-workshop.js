/* Candidate comparison and build controls shared by the planar workshops: the
   flat world's, the ringworld's and the doughnut planet's. */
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

  function button(label, action) {
    const node = element('button', label);
    node.type = 'button';
    node.className = 'btn btn-ghost';
    node.addEventListener('click', action);
    return node;
  }

  const fieldHelp = {
    controls: "Advanced settings include spin, gravity and exact light intensity.",
    physics: "Link radius, spin and gravity, or set independent values for a fictional habitat.",
    radius: "Distance from the spin axis to the floor. In linked mode this also changes circumference.",
    period: "Hours per full rotation. A longer period produces weaker spin gravity.",
    rpm: "Full rotations per minute. Editing this also changes the spin period.",
    speed: "Speed of the floor around the spin axis in kilometres per second.",
    ring_physics_note: "Describe what supplies the extra gravity, or leave this blank.",
    habitat_mode: "Choose how the habitat is supported.",
    home_name: "Name the planet at the centre of the ring.",
    ring_pair_name: "Name the inhabited ring around the planet.",
    home_thesis: "Describe the planet beneath the habitat.",
    home_land: "Choose the land shape of the central planet.",
    home_climate: "Choose the climate bias of the central planet.",
    home_fate: "Choose the history of the home world.",
    orbit_radius: "Distance from the planet centre to the habitat floor.",
    orbit_tilt: "Tilt of the ring relative to the planet equator.",
    home_radius_km: "Radius of the central planet in kilometres.",
    home_axial_tilt_deg: "Axial tilt of the central planet, setting its seasons and shadow swing.",
    shared_story: "One history across the system: peoples can span rings, with inter-ring trade, travel routes, shared lore and Chronicle.",
    edit_shared_story: "Toggling Shared story keeps every ring’s terrain and climate and rebuilds the system’s shared peoples, trade routes and Chronicle.",
    ring_arrangement: "Build one ringworld or a named system of 2–5 rings orbiting one shared star.",
    system_preset: "Start with coplanar nested rings, a Helios-like crossed gimbal, or role-based rings.",
    system_eclipses: "Let the inner rings cast moving shadows on the outer rings.",
    system_precession: "Let the tilted ring planes slowly change orientation as time passes.",
    system_syzygy_days: "Set the period of the system’s alignment cycle in days.",
    system_ring_count: "How many rings belong to this system (2 to 5).",
    ring_member_name: "Name of the ring currently being edited; every ring keeps its own name.",
    ring_member_role: "Role label for this ring in the system (Primary, Inner, Middle or Outer).",
    ring_plane_tilt_deg: "Tilt of this ring’s plane relative to the system reference plane (0° to 90°).",
    ring_plane_node_deg: "Longitude where this ring’s tilted plane crosses the reference plane.",
    ring_light_source: "Choose a central lamp, a distant star, or lamps along the floor.",
    brightness: "Illustrative incoming power per square metre. Weather and sun angle affect what you feel.",
    ring_globe: "Copy a belt of elevation from a saved globe. The original globe stays in your Library.",
    ring_inclination_deg: "Zero follows the equator. At 90° the belt crosses both poles.",
    ring_node_deg: "Longitude where the centreline crosses the equator heading north.",
    ring_globe_mode: "Copy one great circle at the globe’s own scale, or stretch the whole globe onto the belt with its poles along the rims.",
    ring_globe_phase_deg: "Slide the globe along the belt to choose which part of it sits at the map’s east–west seam.",
    ring_globe_land_mode: "Keep the globe’s coasts, or raise or lower its sea until the belt holds the land share you set.",
    ring_globe_biomes: "Copy land biomes onto dry ground, including custom biomes from the globe.",
    ring_lamp_offset_deg: "Move the central lamp along the spin axis toward one rim. The brightest, warmest strip moves with it.",
    ring_lamp_swing_deg: "The lamp bobs along the axis once a year by this much either side, bringing seasons to the belt.",
    recipe: "Apply a starting set of settings, then adjust individual values.",
    circumference: "Length of the floor shown on the map. Linked dimensions make this the ring’s full circumference.",
    beltWidth: "Distance across the habitable surface from one rim to the other.",
    gravity: "Stronger gravity requires a faster spin at the same radius.",
    rotation_direction: "Reverse the spin to reverse the direction shadows travel around the belt.",
    ring_air_holder: "Terraced walls rise in four steps. A roof seals the belt. A field leaves the edges open.",
    ring_field_inset: "How far the force field stands in from each edge of the belt. The ground outside it is exposed to space: airless, frozen and bare.",
    ring_edge_treatment: "Shelves slope into shallow water. Spillways alternate channels with raised headlands.",
    ring_wall_wear: "Lower the original wall height to show wear, or keep the walls at their built height.",
    ring_rim_height_m: "Height of the walls along both rims. Walls lower than about 40 km cannot hold 99% of an Earth-like atmosphere.",
    ring_keel_thickness_km: "Foundation thickness below the floor, drawn in the section and cutaway and counted in the floor's hoop load. Zero omits it.",
    ring_transit_kmh: "Speed of the maglev along both rims in the Journey Lab. Zero leaves the ring without one.",
    ring_spill_mountains: "Spill mountains: sediment pumped from the seas and piled against the walls.",
    scale: "Choose a habitat size. The 1 AU example maps a 40,000 km stretch of a ring with a radius of one astronomical unit.",
    ring_rim_sea_percent: "Minimum width of the water between each rim and the continents, as a percentage of belt width.",
    stellar_irradiance_wm2: "Incoming light energy per square metre. Higher values supply more heat.",
    ring_daylight: "Choose how much of each lighting cycle the central lamp is visible.",
    ring_screens: "More screens cast more evenly spaced bands of shadow around the ring.",
    custom_daylight: "A value of 0.25 gives six hours of light in a 24-hour cycle.",
    day_length_hours: "Duration of a full light and shadow cycle, independent of the ring’s spin period.",
    ring_landform: "Choose the broad arrangement of land along the belt, such as island chains or a central strait.",
    ring_sectors: "Number of times the terrain pattern repeats in one trip around the ring.",
    ring_pattern_strength: "Higher values make the chosen pattern stand out more against the underlying terrain.",
    vary_land: "Each candidate also tries a different land layout, number of sectors, pattern strength and land share, within the ranges above. Turn off to compare seeds alone.",
    craton_warp: "Increase this to make continental outlines more irregular.",
    max_orogeny_m: "Maximum uplift from mountain building. Higher values can produce taller ranges.",
    trench_depth_m: "Higher values deepen tectonic troughs on generated terrain. At 4,200 m the solver adds no trench relief.",
    river_threshold_km2: "Upstream area needed to draw a river. The terrain grid sets a minimum catchment.",
    flat_wind_turn_deg: "Angle by which winds turn away from the pressure gradient. Zero leaves them unturned.",
    target_land_fraction: "Target fraction of the surface above sea level. For example, 0.35 means about 35% land.",
    civilisation: "Choose whether the world starts with generated towns, your own places, or physical geography alone.",
    realm_source: "Generate political realms or leave their borders for you to draw.",
    generated_languages: "Choose whether to generate languages for this world’s peoples.",
    generated_lore: "Start with suggested stories or leave the writing to you.",
    detail: "Higher levels use a finer terrain grid and take longer to generate.",
    seed: "Reuse a seed with the same settings to recreate terrain. Leave blank for a random seed.",
    count: "Number of new seeds to preview each time you search.",
    name: "Name shown in your Library after the world is built.",
    flat_outline: "Choose a rectangular or elliptical world boundary.",
    flat_width_km: "Physical distance from the western edge of the sheet to its eastern edge.",
    flat_height_km: "Physical distance from the northern edge of the sheet to its southern edge.",
    flat_edge: "Choose open water, a boundary wall, or connected opposite edges on a rectangular sheet.",
    flat_sun: "Choose a stationary sun, one orbiting sun, or two orbiting suns.",
    flat_sun_height_km: "Distance between the sun and the plane of the map.",
    flat_sun_reach: "How far sunlight spreads, measured in half-diagonals of the sheet.",
    flat_season_swing: "How far the sun’s path shifts inward and outward during the year.",
    flat_spin_gradient: "How much wind deflection changes from the centre of the sheet toward its edges.",
    year_length_days: "Number of days in one full seasonal cycle.",
    atmospheric_greenhouse_c: "Temperature adjustment from greenhouse warming, in degrees Celsius.",
    global_mean_precip_mm: "Target annual rainfall averaged over the whole world.",
    sort: "Order the candidates by seed or by a terrain measurement.",
    view: "Choose the map image shown for each candidate.",
    coast: "Show candidates with at least this much coastline.",
    peak: "Show candidates with a peak at least this high.",
    torus_preset: "Apply a starting doughnut, then adjust individual values.",
    torus_major_km: "Distance from the doughnut’s centre to the middle of its tube. The long way round is 2π times this.",
    torus_aspect: "The major radius over the tube’s radius. Near 1 the hole almost closes; above 3 a real ring would bead into moons.",
    torus_density_gcc: "Mean density of the rock. Denser doughnuts pull harder and must spin faster to hold their shape.",
    torus_tube: "Keep the flattened egg shape the spin gives the tube, or set how far it departs from round yourself.",
    torus_tube_scale: "How far the tube’s cross-section departs from a circle: 0 keeps it round, 1 is the shape physics gives, 3 exaggerates it.",
    torus_spin: "Spin at the rate that holds the doughnut’s shape, or set your own day.",
    torus_spin_hours: "Hours per rotation. Faster than the doughnut’s own spin flings the outer equator lighter.",
    torus_star: "Brighten the star until the ground gets Earth’s mean sunlight, or set the star’s light yourself.",
    axial_tilt_deg: "Tilt of the spin axis to the orbit. Without tilt the inner equator never sees the sun.",
    torus_year_earth_days: "Length of the year in Earth days. The almanac counts it in the doughnut’s own short days.",
    torus_landform: "Choose the broad arrangement of land round the doughnut.",
    torus_pattern_strength: "Higher values make the chosen arrangement stand out more against the underlying terrain.",
    torus_physics_note: "Describe what keeps an author’s spin from tearing the doughnut apart, or leave this blank.",
  };

  function explain(control, key, inline) {
    const message = fieldHelp[key];
    if (!message) return;
    const owner = control.closest('label') || control;
    const description = t(message);
    control.setAttribute('aria-description', description);
    if (inline) {
      const hint = element('span');
      hint.className = 'planar-hint';
      hint.textContent = description;
      // The control already exposes this text as its accessible description.
      hint.setAttribute('aria-hidden', 'true');
      control.dataset.tip = message;
      owner.append(hint);
    } else {
      owner.dataset.tip = message;
    }
  }

  /* What each kind of workshop calls its views, its search route and its
     build's progress. */
  const KINDS = {
    flat: {views: [['image', 'Relief'], ['outline', 'Land and water']],
      buildError: 'The flat world could not be built.', empty: 'Search for flat worlds to compare their terrain.',
      building: 'Building the flat world…', subtitle: 'Flat world (experimental)'},
    ring: {views: [['image', 'Unrolled belt'], ['portrait', 'Ring view']],
      buildError: 'The ringworld could not be built.', empty: 'Search for belts to compare their terrain.',
      building: 'Building the ringworld…', subtitle: 'Ringworld'},
    torus: {views: [['image', 'Strip'], ['portrait', 'Doughnut view']],
      buildError: 'The doughnut planet could not be built.', empty: 'Search for doughnut planets to compare their terrain.',
      building: 'Building the doughnut planet…', subtitle: 'Doughnut planet'},
  };

  /* ``onRender`` hears the candidates and the selected one each time the
     list is drawn (the ringworld's stage wears the chosen one's relief). */
  function attach({edit, ring, torus, form, dialog, results, brief, footer, close, submit, batch, status, payload, shapeBand, candidatePayload, onRender, onSelect, varyLand}) {
    const kind = KINDS[torus ? 'torus' : ring ? 'ring' : 'flat'];
    const readCandidatePayload = candidatePayload || payload;
    // A ringworld or a doughnut is built once and its workshop closed.
    const once = Boolean(ring || torus);
    for (const control of brief.querySelectorAll('[name]')) {
      let key = control.name;
      if (!fieldHelp[key] && key.startsWith('edit_')) key = key.slice(5);
      if (key === 'syzygy_days') key = 'system_syzygy_days';
      if (ring && key === 'flat_width_km') key = 'circumference';
      if (ring && key === 'flat_height_km') key = 'beltWidth';
      explain(control, key, ring || key !== 'controls');
    }
    if (edit) {
      const title = dialog.querySelector('header h2, header h3');
      title.removeAttribute('data-i18n');
      title.textContent = t('Edit world setup') + ' · ' + edit.name;
      submit.removeAttribute('data-i18n');
      submit.textContent = t('Review changes');
      for (const key of ['name', 'detail', 'seed']) {
        const field = form.elements[key];
        field?.closest('label')?.setAttribute('hidden', '');
        if (field) field.disabled = true;
      }
    }
    let initialSettings;
    if (edit) queueMicrotask(() => { initialSettings = payload().settings; });
    const views = kind.views;
    const buildError = kind.buildError;
    const cards = element('div');
    cards.className = 'ringworld-cards';
    status.setAttribute('role', 'status');
    const candidates = [];
    let selected = null;
    const shape = window.AtlasWorkshopShape;
    function shapeCard() {
      const body=payload();
      if (body.kind==='ring_system') {
        const band=shapeBand();
        const floor=body.rings.find(row=>row.id===band);
        floor.seed=selected.seed;
        return {workshop:'ring_system',band,system:body};
      }
      const {settings,detail}=body;
      return {workshop:body.kind || 'flat',seed:selected.seed,settings,detail};
    }
    const editable = () => selected && !edit && shape;
    const applied = () => editable() && shape.accepted(shapeCard());
    let nextSeed;
    let searchLand;
    let searching = false;
    let stopped = false;
    let revision = 0;
    let building = false;
    const search = button('Find candidates', runSearch);
    search.title = t('Compare terrain candidates before building.');
    submit.title = edit ? t('Review changes to this saved world before applying them.')
      : t('Build a new world with the settings you chose.');
    const stop = button('Stop search', () => {
      stopped = true;
      stop.disabled = true;
      status.textContent = t('Stopping…');
    });
    const sort = element('select');
    for (const [value, title] of [['seed', 'Seed'], ['coast_km', 'Coastline'], ['peak_m', 'Highest point'],
      ['land_fraction', 'Land share']]) sort.add(new Option(t(title), value));
    sort.setAttribute('aria-label', t('Sort by'));
    const sortLabel = element('label', 'Sort by');
    sortLabel.append(sort);
    const view = element('select');
    for (const [value, label] of views) {
      view.add(new Option(t(label), value));
    }
    const viewHolder = ring ? element('label', 'Preview') : view;
    if (ring) viewHolder.append(view);
    view.setAttribute('aria-label', t('Preview'));
    view.addEventListener('change', render);
    const filters = element('details');
    filters.className = 'ringworld-filters';
    filters.append(element('summary', 'Filters'));
    function minimum(label) {
      const field = element('label', label);
      const input = element('input');
      Object.assign(input, {type: 'number', min: 0, step: 1, placeholder: '0'});
      field.append(input);
      filters.append(field);
      input.addEventListener('input', render);
      return input;
    }
    const coast = minimum('Minimum coastline (km)');
    const peak = minimum('Minimum peak elevation (m)');
    for (const [control, key] of [[sort, 'sort'], [view, 'view'], [coast, 'coast'], [peak, 'peak']]) {
      explain(control, key, ring);
    }
    const matches = element('output');
    filters.append(matches);
    const inspect = element('figure');
    inspect.className = 'ringworld-inspect';
    const shortlist = button('Shortlist', () => {
      shortlist.setAttribute('aria-pressed', String(shortlist.getAttribute('aria-pressed') !== 'true'));
      render();
    });
    shortlist.title = t('Show only the candidates you marked to keep.');
    shortlist.setAttribute('aria-pressed', 'false');
    sort.addEventListener('change', render);
    const chosen = element('output');
    const tools = element('div');
    tools.className = 'ringworld-toolbar';
    tools.append(search, stop, sortLabel, viewHolder, shortlist);
    results.append(element('h3', 'Search results'), tools, filters, status, inspect, cards);
    footer.prepend(chosen);
    const headers = {'Content-Type': 'application/json'};
    async function readResponse(response, errorKey) {
      const result = await response.json().catch(() => { throw new Error(t(errorKey)); });
      if (!response.ok) throw new Error(window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
        || result.error || t(errorKey));
      return result;
    }

    function controls() {
      search.disabled = searching || building;
      if (varyLand) {
        varyLand.parentElement.hidden = Boolean(form.elements.ring_globe?.value);
        varyLand.disabled = searching || building || varyLand.parentElement.hidden;
      }
      search.textContent = t(candidates.length ? 'Find more candidates' : 'Find candidates');
      stop.hidden = !searching;
      submit.disabled = searching || building;
      chosen.textContent = edit ? '' : selected ? t('Selected seed {seed}', {seed: selected.seed}) + (applied() ? ' · '+t('Edited') : '') : t('Build directly or choose a candidate.');
    }

    function openMap(row, opener, edited) {
      const viewer = element('dialog');
      viewer.className = 'planar-map-viewer';
      const heading = element('h2');
      heading.id = dialog.id + '-candidate-heading';
      heading.textContent = t('Seed {seed}', {seed: row.seed}) + ' · ' + (edited ? t('Edited') : view.selectedOptions[0].textContent);
      viewer.setAttribute('aria-labelledby', heading.id);
      const header = element('header');
      header.className = 'panel-title-row';
      const dismiss = button('Close', () => viewer.close());
      header.append(heading, dismiss);
      const stage = element('div');
      stage.className = 'planar-map-stage';
      stage.tabIndex = 0;
      stage.setAttribute('role', 'region');
      stage.setAttribute('aria-labelledby', heading.id);
      const image = element('img');
      image.alt = heading.textContent;
      stage.append(image);
      let zoom = 1;
      const minus = button('Zoom out', () => changeZoom(zoom / 2));
      const fit = button('Fit map', () => changeZoom(1));
      const plus = button('Zoom in', () => changeZoom(zoom * 2));
      const tools = element('div');
      tools.className = 'ringworld-toolbar';
      tools.append(minus, fit, plus);
      function resize() {
        if (!image.naturalWidth || !stage.clientWidth) return;
        const scale = Math.min(stage.clientWidth / image.naturalWidth, stage.clientHeight / image.naturalHeight);
        image.style.width = Math.max(1, Math.floor(image.naturalWidth * scale * zoom)) + 'px';
        minus.disabled = fit.disabled = zoom === 1;
        plus.disabled = zoom === 32;
      }
      function changeZoom(value) {
        const cx = (stage.scrollLeft + stage.clientWidth / 2) / stage.scrollWidth;
        const cy = (stage.scrollTop + stage.clientHeight / 2) / stage.scrollHeight;
        zoom = value;
        resize();
        stage.scrollLeft = cx * stage.scrollWidth - stage.clientWidth / 2;
        stage.scrollTop = cy * stage.scrollHeight - stage.clientHeight / 2;
      }
      image.addEventListener('load', resize);
      image.src = edited?.picture || row[view.value];
      viewer.append(header, tools, stage);
      document.body.append(viewer);
      viewer.showModal();
      const observer = new ResizeObserver(resize);
      observer.observe(stage);
      const closeWithWorkshop = () => viewer.close();
      dialog.addEventListener('close', closeWithWorkshop);
      viewer.addEventListener('close', () => {
        observer.disconnect();
        dialog.removeEventListener('close', closeWithWorkshop);
        viewer.remove();
        if (dialog.open) (results.querySelector('[data-control="' + opener.dataset.control + '"]') || search).focus();
      }, {once: true});
    }

    function mapButton(row, origin) {
      const opener = button('', () => openMap(row, opener, origin==='inspect' && applied()));
      opener.className = 'planar-preview-button';
      opener.title = t('Open the map to inspect its terrain at a larger scale.');
      opener.dataset.control = origin + row.seed;
      opener.setAttribute('aria-haspopup', 'dialog');
      opener.setAttribute('aria-label', t('Enlarge candidate map for seed {seed}', {seed: row.seed}));
      const image = element('img');
      image.alt = '';
      image.src = row[view.value];
      opener.append(image);
      return opener;
    }

    function render() {
      const focused = document.activeElement;
      const matching = candidates.filter(row => row.coast_km >= (coast.valueAsNumber || 0)
        && (!peak.value || row.peak_m >= peak.valueAsNumber));
      matches.textContent = t('{matches} of {count} match', {matches: matching.length, count: candidates.length});
      const visible = matching.filter(row => shortlist.getAttribute('aria-pressed') !== 'true' || row.kept);
      if (sort.value !== 'seed') visible.sort((a, b) => b[sort.value] - a[sort.value]);
      else visible.sort((a, b) => a.seed - b.seed);
      inspect.hidden = !selected;
      inspect.replaceChildren();
      if (selected) {
        const caption = element('figcaption');
        caption.textContent = t('Selected seed {seed}', {seed: selected.seed});
        inspect.append(mapButton(selected, 'inspect'), caption);
        if (editable()) {
          const row = applied();
          const change = button('Shape', () => shape.open(change, shapeCard(), () => {
            render();
            inspect.querySelector('.workshop-shape')?.focus();
          }));
          change.classList.add('workshop-shape');
          change.title = t('Move land or paint coasts before building.');
          if (row) {
            caption.textContent += ' · '+t('Edited');
            inspect.querySelector('img').src=row.picture;
          }
          inspect.append(change);
        }
      }
      cards.replaceChildren();
      for (const row of visible) {
        const card = element('article');
        const title = element('h4');
        title.textContent = t('Seed {seed}', {seed: row.seed});
        const facts = element('dl');
        const rows = [['Land share', figure(row.land_fraction * 100, {minimumFractionDigits: 1, maximumFractionDigits: 1}) + '%'],
          ['Coastline', figure(row.coast_km) + ' km'], ['Highest point', figure(row.peak_m) + ' m']];
        const landCaption = element('p');
        if (row.land) {
          const count = Number(row.land.continents) || 0;
          landCaption.textContent = t('{landform} · {continents} · {share}% land', {
            landform: t(row.land.label),
            continents: t(count === 1 ? '{count} continent' : '{count} continents', {count: figure(count)}),
            share: figure(row.land_fraction * 100, {maximumFractionDigits: 0}),
          });
        }
        if (row.torus) {
          const gravity = row.torus.gravity;
          const g = value => figure(value / 9.80665, {maximumFractionDigits: 2});
          rows.push(['Day', t('{hours} h', {hours: figure(row.torus.spin_hours, {maximumFractionDigits: 2})})],
            ['Gravity', t('{least}–{most} g', {least: g(Math.min(gravity.outer, gravity.inner)), most: g(gravity.most)})]);
          if (row.torus.tube) {
            const percent = Math.round((row.torus.tube.wide_by - 1) * 100);
            rows.push(['Tube shape', percent < 1 ? t('tube round') : t('tube {percent}% wider than tall', {percent})]);
          }
        }
        for (const [key, value] of rows) {
          const fact = element('dd');
          fact.textContent = value;
          facts.append(element('dt', key), fact);
        }
        const select = button(row === selected ? 'Selected' : 'Select', () => {
          selected = selected === row ? null : row;
          if (selected) onSelect?.(selected);
          render();
        });
        const keep = button('Favourite', () => { row.kept = !row.kept; render(); });
        select.title = t('Use this terrain for the build, or click again to clear the choice.');
        keep.title = t('Mark or unmark this terrain as a favourite in this search.');
        for (const [node, pressed, action] of [[select, row === selected, 'select'], [keep, row.kept, 'keep']]) {
          node.setAttribute('aria-pressed', String(Boolean(pressed)));
          node.dataset.control = action + row.seed;
        }
        card.dataset.selected = String(row === selected);
        const preview = mapButton(row, 'preview');
        card.append(preview, title);
        if (row.land) card.append(landCaption);
        card.append(facts, select, keep);
        card.addEventListener('click', event => {
          if (!event.target.closest('button') && !window.getSelection()?.toString()) preview.click();
        });
        cards.append(card);
      }
      if (!visible.length) cards.append(element('p', candidates.length ? 'No candidates match this filter' :
        kind.empty));
      if (focused?.dataset.control && dialog.matches(':modal')) results.querySelector('[data-control="' + focused.dataset.control + '"]')?.focus();
      controls();
      onRender?.({selected, candidates: [...candidates]});
    }

    async function runSearch() {
      if (searching || building || !form.reportValidity()) return;
      const body = readCandidatePayload();
      const requested = Number(batch.value);
      const varyThisSearch = varyLand?.checked && !body.settings.ring_globe;
      if (varyThisSearch) {
        // Choosing a card updates Build. A continued search still samples the
        // author's original land settings until they edit the brief or seed.
        const keys = ['ring_landform', 'ring_sectors', 'ring_pattern_strength', 'target_land_fraction'];
        searchLand ??= Object.fromEntries(keys.map(key => [key, body.settings[key]]));
        Object.assign(body.settings, searchLand);
      }
      nextSeed ??= body.seed ?? (crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648);
      const version = revision;
      searching = true;
      stopped = stop.disabled = false;
      controls();
      let completed = 0;
      status.textContent = t('Finding candidates…');
      try {
        for (; completed < requested && !stopped; completed++) {
          const request = {...body, seed: nextSeed};
          if (varyThisSearch) request.vary_land = true;
          const json = JSON.stringify(request);
          // Each route spelled out, so the endpoint contract sees it.
          const response = torus ? await fetch('/api/torus/candidate', {method: 'POST', headers, body: json})
            : ring ? await fetch('/api/ringworld/candidate', {method: 'POST', headers, body: json})
              : await fetch('/api/flat-world/candidate', {method: 'POST', headers, body: json});
          const row = await readResponse(response, 'The candidates could not be drawn.');
          if (version !== revision) return;
          nextSeed = (row.seed + 1) % 2147483648;
          candidates.push(row);
          render();
          status.textContent = t('Candidates found: {count}', {count: candidates.length});
        }
      } catch (error) {
        if (version === revision) status.textContent = error.message || t('The candidates could not be drawn.');
      } finally {
        searching = false;
        controls();
      }
    }

    function reset() {
      revision++;
      stopped = true;
      candidates.length = 0;
      searchLand = null;
      selected = nextSeed = null;
      status.textContent = '';
      shortlist.setAttribute('aria-pressed', 'false');
      render();
    }
    // A ring system keeps one search per ring: switching rings stores this one and brings the other back.
    function snapshot() {
      return {candidates: [...candidates], selected, nextSeed, searchLand, varyLand: varyLand?.checked};
    }

    function restore(state) {
      if (varyLand) varyLand.checked = state?.varyLand ?? !edit;
      reset();
      if (!state) return;
      candidates.push(...state.candidates);
      selected = candidates.includes(state.selected) ? state.selected : null;
      nextSeed = state.nextSeed;
      searchLand = state.searchLand;
      render();
    }
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (searching || building) return;
      const body = payload();
      const isSystem = body.kind === 'ring_system';
      if (selected && !isSystem) body.seed = selected.seed;
      if (isSystem && !edit) {
        const edits={};
        for (const {id:band} of body.rings) {
          const row=shape.accepted({workshop:'ring_system',band,system:body});
          if (row) edits[band]=row.accepted;
        }
        if (Object.keys(edits).length) body.workshop_shapes=edits;
      } else if (applied()) body.workshop_shape=applied().accepted;
      building = true;
      brief.inert = true;
      results.inert = true;
      close.disabled = true;
      controls();
      try {
        if (edit) {
          if (await edit.apply({...body, initial_settings: initialSettings})) dialog.close();
          return;
        }
        const response = await fetch('/api/flat-world/build', {method: 'POST', headers, body: JSON.stringify(body)});
        const result = await readResponse(response, buildError);
        if (!once && form.elements.seed.value === '') form.elements.seed.value = result.seed ?? body.seed ?? '';
        dialog.close();
        if (once) dialog.remove();
        else reset();
        const bridge = window.AtlasEditorBridge;
        if (result.world_id && bridge?.attachJob) {
          const job = isSystem
            ? {kind: 'generation', startText: t('Building the ring system…'), subtitle: t('Ring system')}
            : {kind: 'generation', startText: t(kind.building), subtitle: t(kind.subtitle)};
          if (!once) job.doneText = t('The flat world is in your Library. View world opens it on the World map.');
          bridge.attachJob(result.world_id, job);
        } else bridge?.followJob?.();
      } catch (error) {
        status.textContent = error.message || t(buildError);
      } finally {
        building = close.disabled = brief.inert = results.inert = false;
        controls();
      }
    });
    dialog.addEventListener('cancel', event => { if (building) event.preventDefault(); });
    dialog.addEventListener('close', () => { stopped = true; });
    render();
    return {reset, snapshot, restore, busy: () => building};
  }

  window.AtlasPlanarWorkshop = Object.freeze({attach});
})();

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
      if (!existing.open) existing.showModal();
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
      label.append(element('span', title), input);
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
    choice('rotation_direction', 'Spin direction', [['prograde', 'Prograde'], ['retrograde', 'Retrograde']]);
    number('ring_rim_height_m', 'Rim height (m)', 1500, 0, 8000, 'any');
    number('ring_rim_sea_percent', 'Sea inside each rim (% of belt width)', 2, 0, 8, 'any');
    section('Lighting');
    number('stellar_irradiance_wm2', 'Central lamp flux (W/m²)', 700, 50, 6000, 'any');
    choice('ring_daylight', 'Lighting', [
      ['0.5', 'Equal day and night'], ['0.25', 'Long nights'], ['0.75', 'Long days'],
      ['1', 'Continuous daylight'], ['custom', 'Custom'],
    ]);
    const screens = number('ring_screens', 'Shadow screens', 1, 1, 32, 1);
    const fraction = number('custom_daylight', 'Daylight fraction', 0.5, 0.1, 1, 'any');
    number('day_length_hours', 'Lighting cycle (hours)', 24, 1, 2000, 'any');
    section('Terrain');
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
    function refresh() {
      for (const input of [sectors, strength]) {
        input.disabled = landform.value === 'continental';
        input.parentElement.hidden = input.disabled;
      }
      width.max = Math.min(20000, circumference.valueAsNumber / 2) || 20000;
      screens.disabled = form.elements.ring_daylight.value === '1';
      screens.parentElement.hidden = screens.disabled;
      fraction.disabled = form.elements.ring_daylight.value !== 'custom';
      fraction.parentElement.hidden = fraction.disabled;
      const radius = circumference.valueAsNumber / (2 * Math.PI);
      const period = 2 * Math.PI * Math.sqrt(radius * 1000 / gravity.valueAsNumber) / 3600;
      reading.textContent = Number.isFinite(period) ? t('Radius {radius} km · spin period {hours} h', {
        radius: Math.round(radius).toLocaleString(), hours: period.toFixed(2),
      }) : '';
    }
    const cards = element('div');
    cards.className = 'ringworld-cards';
    const status = element('p');
    status.setAttribute('role', 'status');
    const candidates = [];
    let selected = null;
    let nextSeed;
    let searching = false;
    let stopped = false;
    let revision = 0;
    let building = false;
    const search = button('Find candidates', runSearch);
    const stop = button('Stop search', () => {
      stopped = true;
      stop.disabled = true;
      status.textContent = t('Stopping…');
    });
    const sort = element('select');
    for (const [value, title] of [['seed', 'Seed'], ['coast_km', 'Coastline'], ['peak_m', 'Highest point'],
      ['land_fraction', 'Land share']]) sort.add(new Option(t(title), value));
    const sortLabel = element('label', 'Sort by');
    sortLabel.append(sort);
    const view = element('select');
    for (const [value, label] of [['image', 'Unrolled belt'], ['portrait', 'Ring view']]) {
      view.add(new Option(t(label), value));
    }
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
    const matches = element('output');
    filters.append(matches);
    const inspect = element('figure');
    inspect.className = 'ringworld-inspect';
    const shortlist = button('Shortlist', () => {
      shortlist.setAttribute('aria-pressed', String(shortlist.getAttribute('aria-pressed') !== 'true'));
      render();
    });
    shortlist.setAttribute('aria-pressed', 'false');
    sort.addEventListener('change', render);
    const submit = element('button', 'Build ringworld');
    submit.type = 'submit';
    submit.className = 'btn btn-primary';
    const chosen = element('output');
    const close = button('Cancel', () => dialog.close());
    const tools = element('div');
    tools.className = 'ringworld-toolbar';
    tools.append(search, stop, sortLabel, view, shortlist);
    results.append(element('h3', 'Search results'), tools, filters, status, inspect, cards);
    const footer = element('div');
    footer.className = 'ringworld-footer';
    footer.append(chosen, close, submit);
    form.append(brief, results, footer);
    dialog.append(heading, description, reading, form);
    document.body.append(dialog);

    function payload() {
      const {name, seed, detail, custom_daylight, recipe, count, ...settings} = Object.fromEntries(new FormData(form));
      if (settings.ring_daylight === 'custom') settings.ring_daylight = custom_daylight;
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'rotation_direction', 'ring_landform'].includes(key)) {
          settings[key] = Number(settings[key]);
        }
      }
      return {kind: 'ringworld', name, detail, settings, ...(seed === '' ? {} : {seed: Number(seed)})};
    }

    const headers = {'Content-Type': 'application/json'};
    async function readResponse(response, errorKey) {
      const result = await response.json().catch(() => { throw new Error(t(errorKey)); });
      if (!response.ok) throw new Error(window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
        || result.error || t(errorKey));
      return result;
    }

    function controls() {
      search.disabled = searching || building;
      search.textContent = t(candidates.length ? 'Find more candidates' : 'Find candidates');
      stop.hidden = !searching;
      submit.disabled = searching || building;
      chosen.textContent = selected ? t('Selected seed {seed}', {seed: selected.seed}) : t('Build directly or choose a candidate.');
    }

    function render() {
      const focused = document.activeElement;
      const matching = candidates.filter(row => row.coast_km >= (coast.valueAsNumber || 0)
        && row.peak_m >= (peak.valueAsNumber || 0));
      matches.textContent = t('{matches} of {count} match', {matches: matching.length, count: candidates.length});
      const visible = matching.filter(row => shortlist.getAttribute('aria-pressed') !== 'true' || row.kept);
      if (sort.value !== 'seed') visible.sort((a, b) => b[sort.value] - a[sort.value]);
      else visible.sort((a, b) => a.seed - b.seed);
      inspect.hidden = !selected;
      inspect.replaceChildren();
      if (selected) {
        const image = element('img');
        image.src = selected[view.value];
        image.alt = t('Seed {seed}', {seed: selected.seed});
        const caption = element('figcaption');
        caption.textContent = t('Selected seed {seed}', {seed: selected.seed});
        inspect.append(image, caption);
      }
      cards.replaceChildren();
      for (const row of visible) {
        const card = element('article');
        const img = element('img');
        img.src = row[view.value];
        img.alt = t('Seed {seed}', {seed: row.seed});
        const title = element('h4');
        title.textContent = t('Seed {seed}', {seed: row.seed});
        const facts = element('dl');
        for (const [key, value] of [['Land share', (row.land_fraction * 100).toFixed(1) + '%'],
          ['Coastline', row.coast_km.toLocaleString() + ' km'], ['Highest point', row.peak_m.toLocaleString() + ' m']]) {
          const fact = element('dd');
          fact.textContent = value;
          facts.append(element('dt', key), fact);
        }
        const select = button(row === selected ? 'Selected' : 'Select', () => { selected = row; render(); });
        const keep = button('Favourite', () => { row.kept = !row.kept; render(); });
        for (const [node, pressed, action] of [[select, row === selected, 'select'], [keep, row.kept, 'keep']]) {
          node.setAttribute('aria-pressed', String(Boolean(pressed)));
          node.dataset.control = action + row.seed;
        }
        card.dataset.selected = String(row === selected);
        card.append(img, title, facts, select, keep);
        cards.append(card);
      }
      if (!visible.length) cards.append(element('p', candidates.length ? 'No candidates match this filter' :
        'Search for belts to compare their terrain.'));
      if (focused?.dataset.control) cards.querySelector('[data-control="' + focused.dataset.control + '"]')?.focus();
      controls();
    }

    async function runSearch() {
      if (searching || building || !form.reportValidity()) return;
      const body = payload();
      const requested = Number(batch.value);
      nextSeed ??= body.seed ?? (crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648);
      const version = revision;
      searching = true;
      stopped = stop.disabled = false;
      controls();
      let completed = 0;
      status.textContent = t('Finding candidates…');
      try {
        for (; completed < requested && !stopped; completed++) {
          const response = await fetch('/api/ringworld/candidate', {method: 'POST', headers,
            body: JSON.stringify({...body, seed: nextSeed})});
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

    brief.addEventListener('input', event => {
      if (event.target === recipe && recipes[recipe.value]) {
        for (const [key, value] of Object.entries(recipes[recipe.value])) form.elements[key].value = value;
      } else if (event.target.name in recipes.garden) recipe.value = 'custom';
      refresh();
      if (['name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'gravity', 'rotation_direction', 'ring_daylight', 'ring_screens', 'custom_daylight',
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg'].includes(event.target.name)) return;
      revision++;
      stopped = true;
      candidates.length = 0;
      selected = nextSeed = null;
      status.textContent = '';
      shortlist.setAttribute('aria-pressed', 'false');
      render();
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (searching || building) return;
      const body = payload();
      if (selected) body.seed = selected.seed;
      building = true;
      brief.inert = true;
      results.inert = true;
      close.disabled = true;
      controls();
      try {
        const response = await fetch('/api/flat-world/build', {method: 'POST', headers, body: JSON.stringify(body)});
        const result = await readResponse(response, 'The ringworld could not be built.');
        dialog.close();
        dialog.remove();
        window.AtlasEditorBridge.attachJob(result.world_id, {kind: 'generation',
          startText: t('Building the ringworld…'), subtitle: t('Ringworld')});
      } catch (error) {
        status.textContent = error.message || t('The ringworld could not be built.');
      } finally {
        building = close.disabled = brief.inert = results.inert = false;
        controls();
      }
    });
    dialog.addEventListener('cancel', event => { if (building) event.preventDefault(); });
    dialog.addEventListener('close', () => {
      stopped = true;
      if (source) dialog.remove();
    });
    if (source) {
      const values = {...source.settings, seed: source.seed, detail: source.detail, recipe: 'custom'};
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
    render();
    dialog.showModal();
  }
  window.AtlasRingworldCreate = Object.freeze({open});
})();

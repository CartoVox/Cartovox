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

    const workshop = window.AtlasPlanarWorkshop.attach({ring: true, dialog, form, results, brief, footer,
      close, submit, batch, status: element('p'), payload});
    brief.addEventListener('input', event => {
      if (event.target === recipe && recipes[recipe.value]) {
        for (const [key, value] of Object.entries(recipes[recipe.value])) form.elements[key].value = value;
      } else if (event.target.name in recipes.garden) recipe.value = 'custom';
      refresh();
      if (['name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'gravity', 'rotation_direction', 'ring_daylight', 'ring_screens', 'custom_daylight',
        'stellar_irradiance_wm2', 'day_length_hours', 'flat_wind_turn_deg'].includes(event.target.name)) return;
      workshop.reset();
    });
    if (source) dialog.addEventListener('close', () => dialog.remove(), {once: true});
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
    dialog.showModal();
  }
  window.AtlasRingworldCreate = Object.freeze({open});
})();

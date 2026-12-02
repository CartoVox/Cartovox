/* The ring's dimensions are the length and width of its unrolled inner floor. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };

  function open() {
    const existing = document.getElementById('ringworld-dialog');
    if (existing?.open) return;
    const dialog = element('dialog');
    dialog.id = 'ringworld-dialog';
    dialog.className = 'flat-world-dialog';
    dialog.setAttribute('aria-labelledby', 'ringworld-title');
    const heading = element('h2', 'Ringworld');
    heading.id = 'ringworld-title';
    const description = element('p', 'The inner belt wraps from east to west. Its two rims bound the map.');
    const form = element('form');
    form.className = 'flat-world-form';
    function field(name, title, input) {
      const label = element('label');
      input.name = name;
      label.append(element('span', title), input);
      form.append(label);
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

    const circumference = number('flat_width_km', 'Circumference (km)', 12000, 1000, 40000, 'any');
    const width = number('flat_height_km', 'Belt width (km)', 2000, 500, 20000, 'any');
    const gravity = number('gravity', 'Surface gravity (m/s²)', 9.80665, 0.5, 40, 'any');
    choice('rotation_direction', 'Spin direction', [['prograde', 'Prograde'], ['retrograde', 'Retrograde']]);
    number('ring_rim_height_m', 'Rim height (m)', 1500, 0, 8000, 'any');
    number('stellar_irradiance_wm2', 'Central lamp flux (W/m²)', 700, 50, 6000, 'any');
    choice('ring_daylight', 'Lighting', [
      ['0.5', 'Equal day and night'], ['0.25', 'Long nights'], ['0.75', 'Long days'],
      ['1', 'Continuous daylight'], ['custom', 'Custom'],
    ]);
    const screens = number('ring_screens', 'Shadow screens', 1, 1, 32, 1);
    const fraction = number('custom_daylight', 'Daylight fraction', 0.5, 0.1, 1, 'any');
    number('day_length_hours', 'Lighting cycle (hours)', 24, 1, 2000, 'any');
    number('target_land_fraction', 'Land share', 0.35, 0.05, 0.9, 'any');
    choice('civilisation', 'Settlements', [['full', 'Generated towns'], ['authored', 'Only the places I place'],
      ['none', 'No peoples — a physical world']]);
    choice('realm_source', 'Realms', [['generated', 'Generated realms'], ['authored', 'Only the realms I draw']]);
    choice('generated_languages', 'Languages', [['yes', 'Generate languages'], ['no', 'None']]);
    choice('generated_lore', 'Suggested lore', [['suggestions', 'Suggest lore for me'], ['none', 'None: I bring my own lore']]);
    choice('detail', 'Detail', [['sketch', 'Sketch'], ['quick', 'Quick']]);
    number('seed', 'Seed', '', 0, 2147483647, 1);
    const name = field('name', 'Name', element('input'));
    name.maxLength = 120;

    const reading = element('output');
    function refresh() {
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
    const actions = element('div');
    actions.className = 'flat-world-actions';
    const close = element('button', 'Cancel');
    close.type = 'button';
    close.className = 'btn btn-ghost';
    close.addEventListener('click', () => dialog.close());
    const submit = element('button', 'Build ringworld');
    submit.type = 'submit';
    submit.className = 'btn btn-primary';
    const status = element('p');
    status.setAttribute('role', 'status');
    actions.append(close, submit);
    form.addEventListener('input', refresh);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const values = Object.fromEntries(new FormData(form));
      const {name, seed, detail, custom_daylight, ...settings} = values;
      if (settings.ring_daylight === 'custom') settings.ring_daylight = custom_daylight;
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages') settings[key] = settings[key] === 'yes';
        else if (key !== 'generated_lore' && key !== 'civilisation' && key !== 'realm_source' && key !== 'rotation_direction') {
          settings[key] = Number(settings[key]);
        }
      }
      const body = {kind: 'ringworld', name, detail, settings};
      if (seed !== '') body.seed = Number(seed);
      submit.disabled = true;
      try {
        const response = await fetch('/api/flat-world/build', {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const result = await response.json();
        if (!response.ok) {
          status.textContent = window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error) || result.error;
          return;
        }
        dialog.close();
        window.AtlasEditorBridge.attachJob(result.world_id, {kind: 'generation',
          startText: t('Building the ringworld…'), subtitle: t('Ringworld')});
      } catch {
        status.textContent = t('The ringworld could not be built.');
      } finally {
        submit.disabled = false;
      }
    });
    form.append(actions);
    dialog.append(heading, description, reading, form, status);
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    document.body.append(dialog);
    refresh();
    dialog.showModal();
  }
  window.AtlasRingworldCreate = Object.freeze({open});
})();

/* Flat worlds use the sheet's own geometry, terrain and climate engines. */
(function attachAtlasFlatWorldCreate(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlatWorldCreate = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flatWorldCreateModule() {
  'use strict';
  const numeric = ['flat_width_km', 'flat_height_km', 'flat_sun_height_km', 'flat_sun_reach',
    'flat_season_swing', 'flat_wind_turn_deg', 'flat_spin_gradient', 'target_land_fraction',
    'craton_warp', 'max_orogeny_m', 'stellar_irradiance_wm2', 'year_length_days',
    'atmospheric_greenhouse_c', 'global_mean_precip_mm'];
  const choices = ['flat_outline', 'flat_edge', 'flat_sun', 'civilisation', 'realm_source', 'generated_lore'];
  const continental = {flat_outline: 'rectangle', flat_edge: 'sea', flat_sun: 'circling',
    target_land_fraction: .3, craton_warp: .115, max_orogeny_m: 6100, flat_wind_turn_deg: 0};
  const recipes = {
    continental,
    islands: {...continental, target_land_fraction: .15, craton_warp: .35, max_orogeny_m: 3200},
    highland: {...continental, flat_edge: 'walled', target_land_fraction: .65, max_orogeny_m: 9500},
    twins: {...continental, flat_outline: 'ellipse', flat_sun: 'twin', target_land_fraction: .45},
    wrapped: {...continental, flat_edge: 'wrap', flat_wind_turn_deg: 35, target_land_fraction: .4},
  };
  const terrainFields = new Set(['flat_outline', 'flat_edge', 'flat_width_km', 'flat_height_km',
    'target_land_fraction', 'craton_warp', 'max_orogeny_m', 'detail', 'seed', 'recipe']);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A figure as the reader's language writes it (web/formatting.js): "1.803 km"
  // in German, not the device's "1,803"; an English interface is unchanged.
  const figure = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(Number(value), options, null);
  /* The workshop's steps (web/planar-steps.js), as Ring Create's: each
     fieldset in index.html names the step it shows on. */
  const STEPS = [
    ['sheet', 'Shape & edge', ['A flat map that is the whole world, with its own sun, winds and seasons and no planet behind it.',
      'Start from a preset, then set its outline, its size and what lies at its edge.']],
    ['light', 'Sun & climate', ['Choose the sun, how high it rides and how far its light reaches, then the year, the warmth and the rain.']],
    ['terrain', 'Terrain', ['Choose how much of the sheet is land, how ragged its coasts are and how high its mountains rise.']],
    ['candidates', 'Candidates', ['Search seeds to compare flat worlds made from these settings, or go on to Build without choosing one.']],
    ['build', 'Build', ['Name the world, choose who lives on it, and build it.']],
  ];

  function request(values) {
    const settings = {};
    for (const name of choices) if (values[name]) settings[name] = values[name];
    for (const name of numeric) {
      const value = values[name];
      if (value != null && value !== '' && Number.isFinite(Number(value))) settings[name] = Number(value);
    }
    if (values.generated_languages != null) settings.generated_languages = values.generated_languages === 'yes';
    const body = {settings, detail: ['quick', 'full'].includes(values.detail) ? values.detail : 'sketch'};
    const seed = Number(values.seed);
    if (values.seed != null && values.seed !== '' && Number.isInteger(seed) && seed >= 0) body.seed = seed;
    const name = String(values.name || '').trim();
    if (name) body.name = name.slice(0, 120);
    return body;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    let workshop;
    let template;
    function prepare(dialog, source) {
      const form = dialog.querySelector('form');
      const fields = form.elements;
      for (const select of form.querySelectorAll('label > select')) {
        const caption = select.parentElement.querySelector('span');
        caption.id = select.id + '-label';
        select.setAttribute('aria-labelledby', caption.id);
      }
      const brief = form.querySelector('.ringworld-brief');
      const footer = form.querySelector('.ringworld-footer');
      const close = dialog.querySelector('[data-panel-close]');
      const submit = form.querySelector('[type=submit]');
      const stage = form.querySelector('.shape-preview');
      const reading = doc.createElement('p');
      reading.className = 'ring-stage-reading';
      reading.setAttribute('aria-live', 'polite');
      stage.prepend(reading);
      let chosen = null;
      let picture = null;
      const said = name => fields[name].selectedOptions?.[0]?.textContent || fields[name].value;
      const format = value => figure(value, {maximumSignificantDigits: 4});
      const status = form.querySelector('[role=status]');
      const steps = win.AtlasPlanarSteps.attach({dialog, form, header: dialog.querySelector('header'), close,
        main: form.querySelector('.ring-steps-main'), brief, footer, submit, steps: STEPS, edit: source?.edit,
        story: {shape: 'flat', saved: source?.settings, presets: {recipe: recipes}},
        label: 'Flat world steps', summaryTitle: 'Your flat world',
        rows: () => ({
          sheet: [said('recipe'), said('flat_outline'), t('{width} × {height} km', {
            width: format(fields.flat_width_km.value), height: format(fields.flat_height_km.value)}), said('flat_edge')],
          light: [said('flat_sun'), t('Year {days} days', {days: format(fields.year_length_days.value)})],
          terrain: [t('Land share {share}%', {share: Math.round(Number(fields.target_land_fraction.value) * 100)})],
          candidates: [chosen ? t('Selected seed {seed}', {seed: chosen.seed})
            : fields.seed.value ? t('Seed {seed}', {seed: fields.seed.value}) : t('A new random seed')],
        })});
      const controls = win.AtlasPlanarWorkshop.attach({edit: source?.edit, ring: false, dialog, form, brief,
        results: form.querySelector('.ringworld-results'), footer, close, submit, batch: fields.count,
        status, payload: () => request(Object.fromEntries(new win.FormData(form))),
        onRender: ({selected, candidates}) => {
          // The sheet wears the chosen candidate's relief, or the first one's.
          chosen = selected;
          picture = (selected || candidates[0])?.image || null;
          draw();
          steps.summarise();
        }});
      steps.adopt(status);
      // Each recipe's sheet, small, beside the menu: its outline, edge and suns.
      const pictures = win.AtlasShapePreviews?.presetPictures(fields.recipe, (host, key) => {
        win.AtlasShapePreviews.drawFlat(host, {...Object.fromEntries(new win.FormData(form)), ...recipes[key]},
          null, {bare: true});
      });
      /* The sheet as it is set: its outline and edge, the sun's path and
         the reach of its light (shape-previews.js). */
      function draw() {
        const values = Object.fromEntries(new win.FormData(form));
        const sheet = win.AtlasShapePreviews?.drawFlat(stage, values, picture);
        if (!sheet) return;
        reading.textContent = sheet.sun === 'fixed'
          ? t('The sun stands over the middle; its light reaches {reach} km.', {reach: format(Math.round(sheet.reach_km))})
          : t('The sun circles {path} km from the middle, {inner}–{outer} km over the year; its light reaches {reach} km.', {
            path: format(Math.round(sheet.path_km)), inner: format(Math.round(sheet.inner_km)),
            outer: format(Math.round(sheet.outer_km)), reach: format(Math.round(sheet.reach_km))});
      }
      function refresh() {
        const wrap = fields.flat_edge.querySelector('[value="wrap"]');
        wrap.disabled = fields.flat_outline.value !== 'rectangle';
        if (wrap.disabled && fields.flat_edge.value === 'wrap') fields.flat_edge.value = 'sea';
        for (const [field, disabled] of [[fields.flat_season_swing, fields.flat_sun.value === 'fixed'],
          [fields.flat_spin_gradient, Number(fields.flat_wind_turn_deg.value) === 0]]) {
          field.disabled = disabled;
          field.closest('label').hidden = disabled;
        }
        draw();
        pictures?.sync();
        steps.summarise();
      }
      brief.addEventListener('input', event => {
        const key = event.target.name;
        if (key === 'recipe' && recipes[fields.recipe.value]) {
          for (const [setting, value] of Object.entries(recipes[fields.recipe.value])) fields[setting].value = value;
        } else if (Object.hasOwn(continental, key)) fields.recipe.value = 'custom';
        refresh();
        if (terrainFields.has(key)) controls.reset();
      });
      if (source) {
        if (source.edit && source.settings.flat_outline === 'mask') {
          fields.flat_outline.add(new win.Option(t('Drawn outline'), 'mask'));
        }
        const values = {...source.settings, seed: source.seed, detail: source.detail, recipe: 'custom'};
        for (const [key, value] of Object.entries(values)) {
          if (!fields[key] || value == null) continue;
          if (fields[key].type === 'number' && key !== 'seed') {
            fields[key].step = win.AtlasFormatting?.decimalStep(value, fields[key].min) ?? 'any';
          }
          fields[key].value = key === 'generated_languages' ? (value ? 'yes' : 'no') : value;
        }
      }
      refresh();
      dialog.querySelector('[data-panel-close]').addEventListener('click', () => dialog.close());
      return controls;
    }
    function open(source = null) {
      const original = el('flat-world-dialog');
      if (!original) return;
      template ??= original.cloneNode(true);
      if (source) {
        const suffix = source.edit ? 'edit' : 'variant';
        const id = 'flat-world-' + suffix + '-dialog';
        if (el(id)) return;
        const copy = template.cloneNode(true);
        copy.id = id;
        for (const child of copy.querySelectorAll('[id]')) child.id += '-' + suffix;
        copy.setAttribute('aria-labelledby', 'flat-world-title-' + suffix);
        doc.body.append(copy);
        prepare(copy, source);
        copy.addEventListener('close', () => copy.remove(), {once: true});
        copy.showModal();
      } else if (!original.open) {
        workshop ??= prepare(original, null);
        original.showModal();
      }
    }
    function init() {
      el('btn-flat-world')?.addEventListener('click', () => open());
    }
    return {init, open, build: () => el('flat-world-form')?.requestSubmit(), state: () => ({busy: Boolean(workshop?.busy())})};
  }
  const api = {create, request};
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create(document, window);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', api.instance.init, {once: true});
    else api.instance.init();
  }
  return Object.freeze(api);
}));

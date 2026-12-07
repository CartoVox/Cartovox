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
      const controls = win.AtlasPlanarWorkshop.attach({ring: false, dialog, form, brief,
        results: form.querySelector('.ringworld-results'), footer: form.querySelector('.ringworld-footer'),
        close: dialog.querySelector('[data-panel-close]'), submit: form.querySelector('[type=submit]'), batch: fields.count,
        status: form.querySelector('[role=status]'), payload: () => request(Object.fromEntries(new win.FormData(form)))});
      function refresh() {
        const wrap = fields.flat_edge.querySelector('[value="wrap"]');
        wrap.disabled = fields.flat_outline.value !== 'rectangle';
        if (wrap.disabled && fields.flat_edge.value === 'wrap') fields.flat_edge.value = 'sea';
        for (const [field, disabled] of [[fields.flat_season_swing, fields.flat_sun.value === 'fixed'],
          [fields.flat_spin_gradient, Number(fields.flat_wind_turn_deg.value) === 0]]) {
          field.disabled = disabled;
          field.closest('label').hidden = disabled;
        }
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
        if (el('flat-world-variant-dialog')) return;
        const copy = template.cloneNode(true);
        copy.id = 'flat-world-variant-dialog';
        for (const child of copy.querySelectorAll('[id]')) child.id += '-variant';
        copy.setAttribute('aria-labelledby', 'flat-world-title-variant');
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

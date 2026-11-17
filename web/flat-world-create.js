/* CartoVox Create › Flat world (experimental) (docs/design/flat-worlds.md, P1;
   world/flat_world.py).

   The door in Create's import and draw stage opens a sheet of a flat world's
   settings: its shape and size, its edge, its sun, how far the winds turn,
   its land share, detail and seed. Build posts them to
   POST /api/flat-world/build, which simulates the world on its own plane and
   answers its measures and maps; the sheet shows each map
   (GET /api/flat-world/map) and the measures beside them. A flat world is not
   yet a Library world. Loads with the Create workspace. */
(function attachAtlasFlatWorldCreate(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlatWorldCreate = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flatWorldCreateModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english;
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);

  const NUMBER_FIELDS = Object.freeze(['flat_width_km', 'flat_height_km', 'flat_sun_height_km',
    'flat_sun_reach', 'flat_season_swing', 'flat_wind_turn_deg', 'target_land_fraction']);
  const CHOICE_FIELDS = Object.freeze(['flat_outline', 'flat_edge', 'flat_sun']);

  function grouped(value, digits = 0) {
    return localeNumber(Number(value) || 0, {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  /* The sheet's request from its form's values (a plain name → value map). */
  function request(values) {
    const settings = {};
    for (const name of CHOICE_FIELDS) {
      if (values[name]) settings[name] = String(values[name]);
    }
    for (const name of NUMBER_FIELDS) {
      const number = Number(values[name]);
      if (values[name] !== '' && values[name] != null && Number.isFinite(number)) settings[name] = number;
    }
    const body = { settings, detail: values.detail === 'quick' ? 'quick' : 'sketch' };
    const seed = Number(values.seed);
    if (values.seed !== '' && values.seed != null && Number.isInteger(seed) && seed >= 0) body.seed = seed;
    return body;
  }

  /* The measures shown beside the maps, as [label, value] rows. */
  function facts(summary) {
    const range = (stat, unit, digits = 0) => (stat
      ? t('{low} to {high} {unit}', { low: grouped(stat.min, digits), high: grouped(stat.max, digits), unit })
      : '—');
    const sheet = summary.sheet_km || [0, 0];
    return [
      [t('Sheet'), t('{width} × {height} km', { width: grouped(sheet[0]), height: grouped(sheet[1]) })],
      [t('Seed'), String(summary.seed ?? '')],
      [t('Land'), t('{share}% of the world', { share: grouped((summary.land_share || 0) * 100, 1) })],
      [t('Tectonic plates'), grouped(summary.plates)],
      [t('Heights'), range(summary.elevation_m, 'm')],
      [t('Sunlight'), range(summary.insolation_wm2, 'W/m²')],
      [t('Temperature on land'), range(summary.temperature_c, '°C', 1)],
      [t('Rain on land'), range(summary.rain_mm, 'mm')],
      [t('Largest river'), t('{flow} m³/s', { flow: grouped(summary.largest_discharge_m3s) })],
    ];
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    let busy = false;
    let urls = {};

    function status(text, tone = '') {
      const line = el('flat-world-status');
      if (!line) return;
      line.textContent = text || '';
      if (tone) line.dataset.tone = tone; else delete line.dataset.tone;
    }

    function show(name) {
      const image = el('flat-world-map');
      if (!image || !urls[name]) return;
      image.src = `${urls[name]}&t=${Date.now()}`;
      image.alt = t('Flat world map: {name}', {
        name: doc.querySelector(`[data-flat-map="${name}"]`)?.textContent?.trim() || name });
      for (const tab of doc.querySelectorAll('[data-flat-map]')) {
        tab.setAttribute('aria-selected', tab.dataset.flatMap === name ? 'true' : 'false');
      }
    }

    function render(summary) {
      urls = summary.map_urls || {};
      const list = el('flat-world-facts');
      if (list) {
        list.replaceChildren();
        for (const [label, value] of facts(summary)) {
          const term = doc.createElement('dt');
          term.textContent = label;
          const detail = doc.createElement('dd');
          detail.textContent = value;
          list.append(term, detail);
        }
      }
      const result = el('flat-world-result');
      if (result) result.hidden = false;
      const selected = doc.querySelector('[data-flat-map][aria-selected="true"]')?.dataset.flatMap;
      show(selected || 'relief');
    }

    async function build() {
      if (busy) return;
      const form = el('flat-world-form');
      if (!form) return;
      const values = Object.fromEntries(new win.FormData(form).entries());
      busy = true;
      const button = el('flat-world-build');
      if (button) button.disabled = true;
      status(t('Building the flat world…'));
      try {
        const response = await win.fetch('/api/flat-world/build', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(request(values)),
        });
        let body = {};
        try { body = await response.json(); } catch (_error) { body = {}; }
        if (!response.ok) {
          status(say(body.i18n?.error, body.error) || t('The flat world could not be built.'), 'error');
          return;
        }
        const seedField = form.elements?.namedItem?.('seed');
        if (seedField && seedField.value === '') seedField.value = String(body.seed ?? '');
        render(body);
        status(t('Built in {seconds} s.', { seconds: grouped(body.timings_s?.total, 1) }));
      } catch (_error) {
        status(t('The flat world could not be built.'), 'error');
      } finally {
        busy = false;
        if (button) button.disabled = false;
      }
    }

    function init() {
      const dialog = el('flat-world-dialog');
      el('btn-flat-world')?.addEventListener('click', () => {
        if (dialog && !dialog.open) dialog.showModal?.();
      });
      el('flat-world-close')?.addEventListener('click', () => dialog?.close?.());
      el('flat-world-form')?.addEventListener('submit', event => {
        event.preventDefault();
        build();
      });
      for (const tab of doc.querySelectorAll('[data-flat-map]')) {
        tab.addEventListener('click', () => show(tab.dataset.flatMap));
      }
    }

    return Object.freeze({ init, build, show, state: () => ({ busy, urls }) });
  }

  const api = { create, request, facts };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));

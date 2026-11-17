/* CartoVox Create › Flat world (experimental) (docs/design/flat-worlds.md,
   P1-P2; world/flat_world.py).

   The door in Create's import and draw stage opens a sheet of a flat world's
   settings: its shape and size, its edge, its sun, how far the winds turn,
   its land share, detail, seed and name. Build posts them to
   POST /api/flat-world/build, which starts an ordinary generation job of a
   flat world into the Library; the sheet closes and the job is followed in
   the generation dialog and dock like any build, whose View world opens it
   on the World map (flat-world-map.js). Loads with the Create workspace. */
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

  const NUMBER_FIELDS = Object.freeze(['flat_width_km', 'flat_height_km', 'flat_sun_height_km',
    'flat_sun_reach', 'flat_season_swing', 'flat_wind_turn_deg', 'flat_spin_gradient',
    'target_land_fraction']);
  const CHOICE_FIELDS = Object.freeze(['flat_outline', 'flat_edge', 'flat_sun']);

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
    const name = String(values.name || '').trim();
    if (name) body.name = name.slice(0, 120);
    return body;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    let busy = false;

    function status(text, tone = '') {
      const line = el('flat-world-status');
      if (!line) return;
      line.textContent = text || '';
      if (tone) line.dataset.tone = tone; else delete line.dataset.tone;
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
        status(t('Building the flat world into your Library…'));
        el('flat-world-dialog')?.close?.();
        const attach = win.AtlasEditorBridge?.attachJob;
        if (body.world_id && attach) {
          attach(body.world_id, {
            kind: 'generation',
            startText: t('Building the flat world…'),
            subtitle: t('Flat world (experimental)'),
            doneText: t('The flat world is in your Library. View world opens it on the World map.'),
          });
        } else {
          win.AtlasEditorBridge?.followJob?.();
        }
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
    }

    return Object.freeze({ init, build, state: () => ({ busy }) });
  }

  const api = { create, request };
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

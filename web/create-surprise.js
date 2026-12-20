/* Create › Describe › Surprise me: a land shape, a planet and a climate
   rolled for an author with no world in mind yet.

   Whatever the author has set is theirs and is kept, which is the lock: a
   land shape or planet other than the sheet's first one, and every brief
   menu the sheet counts as the author's (world-brief.js "touched"). What
   the last roll set is rolled again by the next one, until the author
   moves it, when it becomes theirs. The story, peoples, tongues, plates,
   limits and Advanced settings are never touched. */
(function attachAtlasCreateSurprise(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateSurprise = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createSurpriseModule() {
    'use strict';

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    // The brief's menus a roll may set: the shape of the world, not its
    // peoples or its story. Rivers and forests follow the climate rolled,
    // rather than being rolled against it (an arid world of great forests).
    const MENUS = Object.freeze([
      'brief-temperature', 'brief-wetness', 'brief-seasons',
      'brief-geology-age', 'brief-coasts', 'brief-mountains',
    ]);
    // Values a surprise never lands on: a flat world is a choice to make.
    const NEVER = Object.freeze({ 'brief-mountains': Object.freeze(['flat']) });
    // The sheet's first land shape and planet: anything else was chosen.
    const FIRST = Object.freeze({ shape: 'balanced', planet: 'earthlike' });
    const WAIT_MS = 4000;

    /* Which of the controls a roll sets, and to what. Each control is
       { name, value, options, own }: `own` when the author set it. A control
       the last roll set (`rolled`) is rolled again even though the sheet
       now counts it as set. A roll never lands on a menu's "from the
       planet" or "from the world" (that is no surprise), and where there
       are several others it lands on one of them, so it is seen to change. */
    function plan(controls, rolled = [], random = Math.random) {
      const again = new Set(rolled);
      const values = {};
      const names = [];
      for (const control of controls || []) {
        if (control.own && !again.has(control.name)) continue;
        const all = (control.options || []).filter(value => value && value !== 'auto');
        const others = all.filter(value => value !== control.value);
        const options = others.length > 1 ? others : all;
        if (!options.length) continue;
        values[control.name] = options[Math.min(options.length - 1, Math.floor(random() * options.length))];
        names.push(control.name);
      }
      return { values, rolled: names };
    }

    function create(doc, win) {
      const node = id => doc.getElementById(id);
      let rolled = [];
      let rolling = false;
      let previous = null;

      function remember(value) {
        previous = value;
        const undo = node('btn-create-undo-surprise');
        if (undo) undo.hidden = !value;
      }

      async function undoVariation() {
        if (rolling || !previous) return;
        rolling = true;
        const button = node('btn-create-surprise');
        button.disabled = true;
        try {
          await previous.restore();
          rolled = previous.rolled;
          remember(null);
          say('');
        } finally {
          rolling = false;
          button.disabled = false;
          button.focus();
        }
      }
      let initialized = false;

      function touched() {
        try { return new Set(win.AtlasEditorBridge?.briefTouched?.() || []); } catch (_error) { return new Set(); }
      }

      function activePill(hostId, key) {
        return node(hostId)?.querySelector('.pill-btn.active')?.dataset?.[key] || '';
      }

      function pillValues(hostId, key) {
        return [...(node(hostId)?.querySelectorAll('.pill-btn') || [])]
          .map(pill => pill.dataset[key]).filter(Boolean);
      }

      function controls() {
        const own = touched();
        const shape = activePill('preset-pills', 'preset');
        const planet = activePill('planet-pills', 'profile');
        const list = [
          { name: 'shape', value: shape, options: pillValues('preset-pills', 'preset'),
            own: Boolean(shape) && shape !== FIRST.shape },
          { name: 'planet', value: planet, options: pillValues('planet-pills', 'profile'),
            own: Boolean(planet) && planet !== FIRST.planet },
        ];
        for (const id of MENUS) {
          const select = node(id);
          if (!select) continue;
          list.push({ name: id, value: select.value, own: own.has(id),
            options: [...select.options].map(option => option.value)
              .filter(value => !(NEVER[id] || []).includes(value)) });
        }
        return list;
      }

      /* A pill's click goes through its own controller (a land shape may
         ask before replacing changed settings); the roll waits for the
         pill to light, and leaves it if the author declines. */
      async function choosePill(hostId, key, value) {
        const pill = [...(node(hostId)?.querySelectorAll('.pill-btn') || [])]
          .find(item => item.dataset[key] === value);
        if (!pill) return false;
        pill.click();
        const started = Date.now();
        while (Date.now() - started < WAIT_MS) {
          if (activePill(hostId, key) === value) return true;
          await new Promise(resolve => win.setTimeout(resolve, 60));
        }
        return activePill(hostId, key) === value;
      }

      function shown(name) {
        if (name === 'shape') return node('preset-pills')?.querySelector('.pill-btn.active')?.textContent.trim() || '';
        if (name === 'planet') return node('planet-pills')?.querySelector('.pill-btn.active')?.textContent.trim() || '';
        return node(name)?.selectedOptions?.[0]?.textContent.trim() || '';
      }

      function say(text) {
        const note = node('create-surprise-note');
        if (note) note.textContent = text;
      }

      async function surprise() {
        if (rolling) return false;
        const roll = plan(controls(), rolled);
        if (!roll.rolled.length) {
          say(t('Everything here is your own choice. Put a menu back to its first value and Surprise me rolls it.'));
          return false;
        }
        rolling = true;
        const button = node('btn-create-surprise');
        if (button) button.disabled = true;
        const before = { rolled };
        if (win.CustomEvent) doc.dispatchEvent(new win.CustomEvent('atlas:before-variation', { detail: before }));
        const done = [];
        try {
          // The menus first: once set they hold through the land shape's
          // and the planet's starting values, and the sheet's note on the
          // switch names them as they now stand.
          for (const id of MENUS) {
            const select = node(id);
            if (!(id in roll.values) || !select) continue;
            select.value = roll.values[id];
            select.dispatchEvent(new win.Event('change', { bubbles: true }));
            done.push(id);
          }
          if ('shape' in roll.values && await choosePill('preset-pills', 'preset', roll.values.shape)) done.unshift('shape');
          if ('planet' in roll.values && await choosePill('planet-pills', 'profile', roll.values.planet)) {
            done.splice(done[0] === 'shape' ? 1 : 0, 0, 'planet');
          }
        } finally {
          rolling = false;
          if (button) button.disabled = false;
        }
        if (done.length && before.restore) remember(before);
        rolled = done;
        say(t('Rolled {list}. Anything you set yourself is kept; Surprise me again rolls these.', {
          list: done.map(shown).filter(Boolean).join(' · '),
        }));
        return true;
      }

      /* The author moving a rolled control makes it theirs. */
      function onAuthorChange(event) {
        if (rolling || !event.isTrusted) return;
        const pill = event.target?.closest?.('#preset-pills .pill-btn, #planet-pills .pill-btn');
        const name = pill ? (pill.closest('#preset-pills') ? 'shape' : 'planet') : event.target?.id;
        if (previous && (pill || event.type !== 'click' || event.target?.closest?.(
          '#btn-reset-create-defaults, [data-planet], [data-thesis-apply], [data-route-choice], [data-brief-genre]'))) {
          remember(null);
          say('');
        }
        if (!name || !rolled.includes(name)) return;
        rolled = rolled.filter(item => item !== name);
        say('');
      }

      function init() {
        if (initialized) return;
        const button = node('btn-create-surprise');
        if (!button) return;
        initialized = true;
        button.addEventListener('click', () => { surprise(); });
        node('btn-create-undo-surprise')?.addEventListener('click', undoVariation);
        doc.addEventListener('input', onAuthorChange, true);
        doc.addEventListener('change', onAuthorChange, true);
        doc.addEventListener('click', onAuthorChange, true);
      }

      return Object.freeze({ init, surprise, rolled: () => [...rolled] });
    }

    const api = { create, plan, MENUS, NEVER };
    if (typeof document !== 'undefined' && typeof window !== 'undefined') {
      const instance = create(document, window);
      api.instance = instance;
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
      } else {
        instance.init();
      }
    }
    return api;
  }));

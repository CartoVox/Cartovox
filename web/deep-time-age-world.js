/* CartoVox Deep Time: Age my world. A history whose first era is a globe
   the author already built -- its plates, land and climate -- run 100 to
   400 million years forward (world/geologic_from_world.py). The world is
   only read; keeping an era builds a new world, as any kept era does.
   geologic-history.js creates this beside its own controls and follows the
   job it starts. */
(function attachAtlasDeepTimeAgeWorld(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDeepTimeAgeWorld = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function deepTimeAgeWorldModule() {
    'use strict';

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const follow = context.follow || (() => {});
      const busy = context.busy || (() => false);
      const t = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let sources = [];
      let preferred = '';
      let years = 100;
      let loading = null;
      let starting = false;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function chosen() {
        const id = node('history-age-world-select')?.value || '';
        return sources.find(row => row.id === id) || null;
      }

      function setNote(text) {
        const note = node('history-age-world-note');
        if (note) note.textContent = text;
      }

      function update() {
        const button = node('btn-age-world');
        const row = chosen();
        let reason = '';
        if (!sources.length) reason = t('Build a globe world first, then age it here.');
        else if (!row) reason = t('Choose a world to age.');
        else if (!row.supported) reason = t(row.reason || 'This world can’t be aged yet.');
        else if (busy()) reason = t('Wait for the current geological cycle to finish.');
        if (button) {
          const setDisabled = win.AtlasInteractionState?.setDisabled;
          if (setDisabled) setDisabled(button, Boolean(reason), reason);
          else button.disabled = Boolean(reason);
        }
        setNote(reason || t('{world} as built is the first era, then {years} million years forward. Keeping an era builds a new world; {world} stays as it is.', {
          world: row.name, years }));
        doc.querySelectorAll?.('[data-age-myr]').forEach(pill => {
          pill.setAttribute('aria-checked', String(Number(pill.dataset.ageMyr) === years));
        });
      }

      async function load() {
        if (loading) return loading;
        loading = (async () => {
          const select = node('history-age-world-select');
          try {
            const response = await request('/api/geologic-history/world-sources');
            const data = await response.json();
            sources = Array.isArray(data.worlds) ? data.worlds : [];
          } catch (_error) {
            sources = [];
          }
          if (select) {
            const want = preferred || select.value || state.activeWorldId || '';
            select.replaceChildren?.();
            for (const row of sources) {
              const option = doc.createElement('option');
              option.value = row.id;
              option.textContent = row.supported ? row.name
                : t('{world} · not supported yet', { world: row.name });
              select.append(option);
            }
            const first = sources.find(row => row.supported) || sources[0];
            select.value = sources.some(row => row.id === want) ? want : (first?.id || '');
            select.disabled = !sources.length;
          }
          preferred = '';
          update();
        })();
        try { await loading; } finally { loading = null; }
      }

      async function start() {
        const row = chosen();
        update();
        if (starting || !row?.supported || busy()) return;
        starting = true;
        setNote(t('Starting to age {world}…', { world: row.name }));
        try {
          const payload = { world_id: row.id, extra_myr: years };
          const send = (asked, fetch = request) => fetch('/api/geologic-history/from-world', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked),
          });
          const costs = win.AtlasJobCosts;
          const response = await (costs ? costs.send(request, send, payload,
            said => costs.display(node('history-age-world-cost'), said)) : send(payload));
          const job = await response.json();
          if (!response.ok) throw new Error(costs?.text(job.cost, 'error') || job.error || t('Could not age this world'));
          if (!job.history_id || !job.job_url) throw new Error(t('The server did not return a geological job'));
          follow(job.history_id);
          setNote(t('Aging {world} by {years} million years. The timeline opens when the eras are saved.', {
            world: row.name, years }));
        } catch (error) {
          setNote(t('Could not age this world: {error}', { error: error.message }));
        } finally {
          starting = false;
        }
      }

      /* Open the panel on a world: the open one from the World, or the
         command search's "Age my world". */
      function reveal(worldId = state.activeWorldId) {
        const box = node('history-age-world');
        preferred = worldId || '';
        if (box) box.open = true;
        box?.scrollIntoView?.({ block: 'nearest' });
        return load().then(() => node('history-age-world-select')?.focus?.());
      }

      function init() {
        listen(node('history-age-world'), 'toggle', event => {
          if (event.currentTarget.open) load();
        });
        listen(node('history-age-world-select'), 'change', update);
        doc.querySelectorAll?.('[data-age-myr]').forEach(pill => listen(pill, 'click', () => {
          years = Number(pill.dataset.ageMyr) || 100;
          update();
        }));
        listen(node('btn-age-world'), 'click', start);
        if (node('history-age-world')?.open) load();
      }

      function dispose() {
        while (listeners.length) {
          const [target, type, handler] = listeners.pop();
          target.removeEventListener?.(type, handler);
        }
      }

      return Object.freeze({ init, dispose, reveal, refresh: load, update });
    }

    return { create };
  }));

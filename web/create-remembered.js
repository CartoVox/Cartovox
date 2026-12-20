/* What Create remembers from an earlier session, shown before it is built.

   Create keeps its inputs in the browser, so the realms, tongues, placed
   areas and tectonic plan an author made weeks ago are still there the next
   time they open it -- and used to go into every world built since without
   being seen. Nothing rides along unseen now. Describe lists what an earlier
   session left, with Remove for each and Keep them / Clear all; Build lists
   the nations going in and asks once about anything still unanswered.

   "Earlier" is decided per item. When a source is first read in this window
   its items are the baseline; anything that appears after it (added, typed,
   or brought in from a recipe) is this session's. Answering Keep, Include,
   or editing a realm makes a remembered item this session's too. That set
   lives in sessionStorage, so a reload of the same window does not ask
   again and a new session does. */
(function attachAtlasCreateRemembered(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateRemembered = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createRememberedModule() {
    'use strict';

    const SESSION_KEY = 'cartovox.createSession.v1';
    // A bound on what one window remembers answering; old answers go first.
    const MAX_KEPT = 400;
    const KIND_ORDER = Object.freeze(['nations', 'tongues', 'areas', 'tectonic']);

    const fill = (key, values = {}) => String(key).replace(/\{(\w+)\}/g,
      (match, name) => (name in values ? String(values[name]) : match));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? fill(key, values);

    /* A short, stable name for a tectonic plan's content: an edit to the
       plan makes it a new one, which is this session's. */
    function planKey(plan) {
      const text = JSON.stringify(plan);
      let hash = 5381;
      for (let index = 0; index < text.length; index += 1) {
        hash = ((hash << 5) + hash + text.charCodeAt(index)) | 0;
      }
      return `plan-${(hash >>> 0).toString(36)}`;
    }

    /* Each kind of input Create keeps in the browser and builds into the
       next world, read through the app's own controllers. The World Brief
       counts once it has been read back from storage (state.briefRestored). */
    function appSources(context) {
      const { services, state } = context;
      const briefReady = () => Boolean(state.briefRestored);
      return [
        {
          kind: 'nations',
          ready: () => services.nationBriefDomain.isInitialized(),
          items: () => services.nationBriefDomain.named().map(realm => ({
            key: realm.key, name: realm.name,
            detail: realm.capital ? t('capital {name}', { name: realm.capital }) : '',
          })),
          remove: keys => services.nationBriefDomain.removeKeys(keys),
        },
        {
          kind: 'tongues',
          ready: briefReady,
          items: () => (state.activeBrief?.naming?.tongues || []).filter(row => row?.id)
            // Unnamed, its id ("tongue") read as a name in "Include these?".
            .map(row => ({ key: row.id, name: String(row.name || '').trim() || t('An unnamed tongue') })),
          remove: (keys) => {
            const gone = new Set(keys);
            const naming = state.activeBrief?.naming;
            if (!Array.isArray(naming?.tongues)) return;
            naming.tongues = naming.tongues.filter(row => !gone.has(row?.id));
            services.tonguesDomain.render();
            services.worldBriefDomain.save();
            context.actions?.renderBriefFamilyRules?.();
          },
        },
        {
          kind: 'areas',
          ready: briefReady,
          items: () => (state.activeBrief?.region_briefs || []).filter(row => row?.id)
            .map(row => ({ key: row.id, name: String(row.name || '').trim() || t('An unnamed area') })),
          remove: keys => services.worldBriefDomain.removePlaces(keys),
        },
        {
          kind: 'tectonic',
          ready: () => services.tectonicDirectorDomain.isInitialized(),
          items: () => {
            const plan = services.tectonicDirectorDomain.payload();
            return plan ? [{ key: planKey(plan),
              name: String(plan.name || '').trim() || t('Your tectonic plan'),
              detail: t('{count} plates', { count: (plan.plates || []).length }) }] : [];
          },
          remove: () => services.tectonicDirectorDomain.clearAll(),
        },
      ];
    }

    function kindLabel(kind) {
      if (kind === 'nations') return t('Nation');
      if (kind === 'tongues') return t('Tongue');
      if (kind === 'areas') return t('Drawn area');
      return t('Tectonic plan');
    }

    function create(context = {}) {
      const doc = context.document || {};
      const session = context.session || (() => { try { return globalThis.sessionStorage; } catch (_error) { return null; } })()
        || { getItem: () => null, setItem: () => {} };
      const escapeHtml = context.escapeHtml || context.actions?.escapeHtml || (value => String(value));
      const requestConfirmation = context.requestConfirmation || context.actions?.requestConfirmation;
      const sources = () => (context.sources ? context.sources() : appSources(context)).filter(Boolean);
      const changed = () => {
        if (context.onChange) { context.onChange(); return; }
        const nations = context.services?.nationBriefDomain;
        if (nations?.isInitialized?.()) nations.render();
        context.actions?.renderCreateContractInputs?.();
      };
      const listeners = [];
      // Per kind: the keys seen at the last reading, once its source is ready.
      const seen = new Map();
      let kept = readKept();
      let initialized = false;
      // While Create is being reset or restored, nothing it writes is new work.
      let paused = 0;
      // What each host last showed, so a keystroke elsewhere rewrites nothing.
      const shown = new Map();

      function show(host, markup) {
        host.hidden = !markup;
        if (shown.get(host.id) === markup) return;
        shown.set(host.id, markup);
        host.innerHTML = markup;
      }

      function readKept() {
        try {
          const saved = JSON.parse(session.getItem(SESSION_KEY) || 'null');
          return new Set(Array.isArray(saved?.kept) ? saved.kept.map(String) : []);
        } catch (_error) {
          return new Set();
        }
      }

      function writeKept() {
        const list = [...kept].slice(-MAX_KEPT);
        kept = new Set(list);
        try { session.setItem(SESSION_KEY, JSON.stringify({ kept: list })); } catch (_error) {
          /* without sessionStorage the answers last while the page is open */
        }
      }

      const fullKey = (kind, key) => `${kind}:${key}`;

      function itemsOf(source) {
        return (source.items?.() || []).filter(item => item && item.key)
          .map(item => ({ ...item, kind: source.kind, id: fullKey(source.kind, item.key) }));
      }

      /* Read every ready source: the first reading is its baseline, and
         what appears after it is this session's work. */
      function sync() {
        if (paused) return;
        let changed = false;
        sources().forEach((source) => {
          if (source.ready && !source.ready()) return;
          const current = new Set(itemsOf(source).map(item => item.id));
          const before = seen.get(source.kind);
          if (before) {
            current.forEach((id) => {
              if (!before.has(id) && !kept.has(id)) { kept.add(id); changed = true; }
            });
          }
          seen.set(source.kind, current);
        });
        if (changed) writeKept();
      }

      /* Start the readings again from what is there now, marking nothing:
         after Start a new brief and its Undo, what came back is exactly
         as remembered as it was. */
      function rebaseline() {
        seen.clear();
        sync();
      }

      function pause() {
        paused += 1;
      }

      function resume() {
        paused = Math.max(0, paused - 1);
        if (paused) return;
        rebaseline();
        render();
      }

      /* What an earlier session left and this one has not answered. */
      function earlier() {
        sync();
        const rows = [];
        sources().forEach((source) => {
          if (source.ready && !source.ready()) return;
          const baseline = seen.get(source.kind) || new Set();
          itemsOf(source).forEach((item) => {
            if (baseline.has(item.id) && !kept.has(item.id)) rows.push(item);
          });
        });
        return rows.sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind));
      }

      function isEarlier(kind, key) {
        return earlier().some(item => item.id === fullKey(kind, key));
      }

      /* The author touched it in this session: it is theirs now. */
      function markEdited(kind, key) {
        const id = fullKey(kind, key);
        if (kept.has(id)) return;
        kept.add(id);
        writeKept();
        render();
      }

      /* Keep (or Include) the remembered items: they go into the build. */
      function keep(ids = null) {
        const chosen = ids ? new Set(ids) : null;
        earlier().forEach((item) => {
          if (!chosen || chosen.has(item.id)) kept.add(item.id);
        });
        writeKept();
        render();
        changed();
        return true;
      }

      /* Take remembered items out of Create, each through its own source. */
      function remove(ids = null) {
        const chosen = ids ? new Set(ids) : null;
        const byKind = new Map();
        earlier().forEach((item) => {
          if (chosen && !chosen.has(item.id)) return;
          if (!byKind.has(item.kind)) byKind.set(item.kind, []);
          byKind.get(item.kind).push(item.key);
        });
        sources().forEach((source) => {
          const keys = byKind.get(source.kind);
          if (keys?.length) source.remove?.(keys);
        });
        sync();
        render();
        changed();
        return [...byKind.values()].reduce((total, keys) => total + keys.length, 0);
      }

      function names(rows) {
        return rows.map(item => item.name).join(', ');
      }

      function onlyNations(rows) {
        return rows.length > 0 && rows.every(item => item.kind === 'nations');
      }

      function headline(rows) {
        if (onlyNations(rows)) {
          return rows.length === 1
            ? t('1 nation you named earlier will be in this world')
            : t('{count} nations you named earlier will be in this world', { count: rows.length });
        }
        return rows.length === 1
          ? t('1 thing you made earlier will be in this world')
          : t('{count} things you made earlier will be in this world', { count: rows.length });
      }

      function question(rows) {
        return onlyNations(rows)
          ? t('Include these nations from an earlier session?')
          : t('Include these from an earlier session?');
      }

      function chip(item) {
        const label = item.detail ? `${item.name} · ${item.detail}` : item.name;
        return `<li class="create-remembered-item" data-remembered-id="${escapeHtml(item.id)}">
            <span class="create-remembered-kind">${escapeHtml(kindLabel(item.kind))}</span>
            <span class="create-remembered-name" data-i18n-ignore>${escapeHtml(label)}</span>
            <button type="button" class="icon-btn create-remembered-remove" data-remembered-remove="${escapeHtml(item.id)}"
                    aria-label="${escapeHtml(t('Remove {name}', { name: item.name }))}">×</button>
          </li>`;
      }

      /* Describe: what an earlier session left, each with Remove. */
      function renderDescribe(rows) {
        const host = doc.getElementById?.('create-remembered');
        if (!host) return;
        if (!rows.length) {
          show(host, '');
          return;
        }
        show(host, `<div class="create-remembered-head">
            <strong id="create-remembered-title">${escapeHtml(headline(rows))}</strong>
            <p class="create-remembered-note">${escapeHtml(t('Saved in an earlier session. Remove what you do not want, or keep them for this world.'))}</p>
          </div>
          <ul class="create-remembered-list" aria-labelledby="create-remembered-title">${rows.map(chip).join('')}</ul>
          <div class="create-remembered-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-remembered-keep>${escapeHtml(t('Keep them'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-remembered-clear>${escapeHtml(t('Clear all'))}</button>
          </div>`);
      }

      /* Build: every nation the author named, and the one question. */
      function renderBuild(rows) {
        const host = doc.getElementById?.('create-build-nations');
        if (!host) return;
        const nations = (sources().find(source => source.kind === 'nations')?.items?.() || []);
        if (!nations.length && !rows.length) {
          show(host, '');
          return;
        }
        const listed = nations.map(item => (item.detail ? `${item.name} (${item.detail})` : item.name)).join(', ');
        show(host, `${nations.length ? `<p class="create-build-nations-list">
            <strong>${escapeHtml(nations.length === 1 ? t('1 nation you named') : t('{count} nations you named', { count: nations.length }))}</strong>
            <span data-i18n-ignore>${escapeHtml(listed)}</span></p>` : ''}
          ${rows.length ? `<div class="create-remembered-question" role="group" aria-labelledby="create-build-remembered-title">
            <strong id="create-build-remembered-title">${escapeHtml(question(rows))}</strong>
            <p data-i18n-ignore>${escapeHtml(names(rows))}</p>
            <div class="create-remembered-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-remembered-keep>${escapeHtml(t('Include them'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-remembered-clear>${escapeHtml(t('Remove them'))}</button>
            </div>
          </div>` : ''}`);
      }

      function render() {
        const rows = earlier();
        renderDescribe(rows);
        renderBuild(rows);
        return rows;
      }

      /* Before a build: ask once about anything still unanswered. True
         when the build may go on; Cancel builds nothing. */
      async function confirmBuild() {
        const rows = earlier();
        if (!rows.length) return true;
        if (typeof requestConfirmation !== 'function') return true;
        const answer = await requestConfirmation({
          eyebrow: 'Create',
          title: question(rows),
          description: t('Saved in an earlier session and not changed since: {names}. Include them in this world, or remove them from Create.', { names: names(rows) }),
          confirmLabel: t('Include them'),
          alternativeLabel: t('Remove them'),
        });
        if (answer === true) return keep(rows.map(item => item.id));
        if (answer === 'alternative') {
          remove(rows.map(item => item.id));
          return true;
        }
        return false;
      }

      function onClick(event) {
        const one = event.target?.closest?.('[data-remembered-remove]');
        if (one) { remove([one.dataset.rememberedRemove]); return; }
        if (event.target?.closest?.('[data-remembered-keep]')) { keep(); return; }
        if (event.target?.closest?.('[data-remembered-clear]')) remove();
      }

      function listen(target, type, handler) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      /* ---- Start a new brief's one Undo ------------------------------- */

      let pendingUndo = null;

      function storage() {
        try { return context.storage || globalThis.localStorage || null; } catch (_error) { return null; }
      }

      /* What Undo needs to put a brief back: the stored keys as they were,
         and the few choices that live only on the page. */
      function snapshot(keys) {
        const store = storage();
        const saved = {};
        (keys || []).forEach((key) => {
          try { saved[key] = store?.getItem(key) ?? null; } catch (_error) { saved[key] = null; }
        });
        return {
          saved,
          seed: doc.getElementById?.('header-seed-input')?.value ?? '',
          preset: context.state?.activePreset || 'balanced',
          planet: context.services?.planetClassificationDomain?.currentProfile?.() || null,
        };
      }

      function showUndo(visible) {
        const bar = doc.getElementById?.('create-new-brief-undo');
        if (bar) bar.hidden = !visible;
        const status = doc.getElementById?.('create-new-brief-status');
        if (status) status.textContent = visible ? t('A new brief is started. Everything Create remembered is cleared.') : '';
      }

      function offerUndo(undo) {
        pendingUndo = undo || null;
        showUndo(Boolean(pendingUndo));
      }

      /* Put the brief back as Start a new brief found it, through each
         controller's own restore, and exactly as remembered as it was. */
      async function undo() {
        const held = pendingUndo;
        if (!held) return false;
        offerUndo(null);
        const store = storage();
        Object.entries(held.saved).forEach(([key, value]) => {
          try {
            if (value === null) store?.removeItem(key);
            else store?.setItem(key, value);
          } catch (_error) { /* the page keeps what it restores */ }
        });
        const { actions, services } = context;
        pause();
        try {
          await actions.trackWork(async () => {
            const seed = doc.getElementById?.('header-seed-input');
            if (seed) seed.value = held.seed;
            actions.syncPresetUI(held.preset);
            if (held.planet) await services.planetClassificationDomain.select(held.planet, { applyStarter: false });
            await actions.loadSettingsSchema({ reset: true });
            await actions.restoreSettingsDraft();
            services.createGenerationControlsDomain.restorePreferences();
            services.nationBriefDomain.reload();
            services.tectonicDirectorDomain.reload();
            await services.worldBriefDomain.load();
            actions.restoreCandidateWorkspace();
            actions.renderSeedGrid(context.state?.candidateWorlds || []);
            actions.setRecipeStatus(t('Your earlier brief is back.'));
            actions.renderCreateContractInputs();
            actions.loadCreationChecklist();
          }, {
            control: doc.getElementById?.('btn-create-new-brief-undo'),
            working: 'Restoring…',
            notice: false,
          });
        } finally {
          resume();
        }
        return true;
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        // A variation changes the land preset, its settings and the brief.
        // Leave unrelated work (the roster, seed, imports and candidates) alone.
        listen(doc, 'atlas:before-variation', event => {
          const { actions, services } = context;
          const brief = services.worldBriefDomain;
          brief.collect();
          const held = snapshot(['cartovox.settingsDraft.v1']);
          const before = brief.state();
          event.detail.restore = async () => {
            actions.syncPresetUI(held.preset);
            if (held.planet) await services.planetClassificationDomain.select(held.planet, { applyStarter: false });
            await actions.loadSettingsSchema({ reset: true });
            const key = 'cartovox.settingsDraft.v1';
            if (held.saved[key] !== null) {
              storage()?.setItem(key, held.saved[key]);
              await actions.restoreSettingsDraft();
            }
            brief.restoreVariation(before);
          };
        });
        listen(doc.getElementById?.('create-remembered'), 'click', onClick);
        listen(doc.getElementById?.('create-build-nations'), 'click', onClick);
        listen(doc.getElementById?.('btn-create-new-brief-undo'), 'click', () => { undo(); });
        // The roster marks its rows through this controller, which the app
        // only hands out once init has returned: repaint it just after.
        if (render().length) Promise.resolve().then(() => { if (initialized) changed(); });
        return controller;
      }

      function dispose() {
        while (listeners.length) {
          const { target, type, handler } = listeners.pop();
          target.removeEventListener?.(type, handler);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init, dispose, render, sync, rebaseline, pause, resume, earlier, isEarlier, markEdited,
        keep, remove, confirmBuild, snapshot, offerUndo, undo, isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, SESSION_KEY, planKey };
  }));

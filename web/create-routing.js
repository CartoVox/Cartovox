/* CartoVox entry-path and author-purpose routing controller. */
(function attachAtlasCreateRouting(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateRouting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createRoutingModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    // The catalog's ways in and purposes (world/workflows.py) are catalog
    // messages, said in the reader's language as the choices are drawn.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const ROUTE_KEY = 'cartovox.createRoute';
    const ROUTE_TIMEOUT_MS = 4000;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const storage = context.storage || {};
      const workflow = context.workflow || {};
      const fetch = context.fetch || (async () => ({
        json: async () => ({}),
      }));
      const escapeHtml = context.escapeHtml || (value => String(value));
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const EventClass = context.Event;
      const route = context.route || workflow.initialRouteState?.() || {
        stage: 'path', path: null, purpose: null, catalog: null,
        resolved: null, surfaceMode: 'loading',
      };
      const removeListeners = [];
      const pendingTimers = new Set();
      let initialized = false;
      let loadVersion = 0;
      let loadTimer = null;
      // Revisiting Start is reversible. Keep the exact active surface until
      // the user commits to a different route, including manual settings.
      let draft = null;
      let revision = 0;

      // Node tests have no window; the task simply runs there.
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler);
        removeListeners.push(() => target.removeEventListener?.(name, handler));
      }

      function defer(callback, delay) {
        let timer = null;
        timer = schedule(() => {
          pendingTimers.delete(timer);
          callback();
        }, delay);
        pendingTimers.add(timer);
        return timer;
      }

      function cancelTimer(timer) {
        if (timer === null) return;
        cancel(timer);
        pendingTimers.delete(timer);
      }

      function createRouteElements() {
        return {
          tab: node('tab-explorer'),
          start: node('create-start'),
          eyebrow: node('create-start-eyebrow'),
          question: node('create-start-question'),
          note: node('create-start-note'),
          choices: node('create-start-choices'),
          back: node('create-start-back'),
          skip: node('create-start-skip'),
          route: node('create-route'),
          title: node('create-route-title'),
          detail: node('create-route-detail'),
          steps: node('create-route-steps'),
          change: node('create-route-change'),
          checklist: node('creation-checklist'),
          workspace: node('create-workspace'),
          foundry: node('create-foundry'),
          nationBrief: node('nation-brief-panel'),
          domesticationIntent: node('domestication-intent'),
        };
      }

      function clearDomesticationIntent() {
        const control = node('brief-domestication-hearths');
        if (!control?.checked) return;
        control.checked = false;
        if (state.activeBrief) context.collectBrief?.();
        context.updateOverrideCount?.();
      }

      function reconcileDomesticationIntent() {
        const surface = workflow.surfaceModel?.(
          route.surfaceMode, route.resolved);
        if (surface?.domestication.clear) clearDomesticationIntent();
      }

      function setCreateRouteSurface(mode, resolved = null) {
        const elements = createRouteElements();
        if (!elements.tab) return;
        const surface = workflow.surfaceModel(mode, resolved);
        route.surfaceMode = surface.mode;
        route.resolved = surface.resolved;
        const flags = surface.flags;
        elements.tab.dataset.createRouteState = surface.mode;
        elements.tab.dataset.createPath = surface.pathId;
        elements.tab.dataset.createPurpose = surface.purposeId;
        if (!surface.asking) {
          delete elements.tab.dataset.createAskingPath;
          // A direct jump to a control can bypass the picker's own Back button.
          if (elements.start?.classList?.contains?.('showing-earth')) node('create-start-earth')?.click();
        }
        elements.tab.dataset.createShowToolbar = String(
          !!flags.show_generation_toolbar);
        elements.tab.dataset.createShowFoundry = String(
          !!flags.show_candidate_search);
        elements.tab.dataset.createShowChecklist = String(
          !!flags.show_checklist);

        const setUnavailable = (element, unavailable) => {
          if (!element) return;
          element.inert = !!unavailable;
          element.setAttribute('aria-hidden', unavailable ? 'true' : 'false');
        };
        setUnavailable(elements.start, surface.unavailable.start);
        setUnavailable(elements.route, surface.unavailable.route);
        setUnavailable(elements.checklist, surface.unavailable.checklist);
        const checklistButton = node('btn-open-checklist');
        if (checklistButton) checklistButton.disabled = !!surface.unavailable.checklist;
        setUnavailable(elements.workspace, surface.unavailable.workspace);
        setUnavailable(elements.foundry, surface.unavailable.foundry);

        if (elements.nationBrief) {
          elements.nationBrief.hidden = !surface.nationBrief.visible;
          elements.nationBrief.open = surface.nationBrief.surfaced;
          elements.nationBrief.classList.toggle(
            'is-purpose-surfaced', surface.nationBrief.surfaced);
        }
        if (elements.domesticationIntent) {
          elements.domesticationIntent.hidden = !surface.domestication.visible;
          reconcileDomesticationIntent();
        }
        defer(() => context.renderCapabilityTour?.(), 0);
      }

      function readSavedRoute() {
        try {
          const raw = storage.getItem?.(ROUTE_KEY);
          const saved = raw ? JSON.parse(raw) : null;
          return saved && saved.path ? saved : null;
        } catch (_error) {
          return null;
        }
      }

      function saveRoute(value) {
        try {
          if (value) storage.setItem?.(ROUTE_KEY, JSON.stringify(value));
          else storage.removeItem?.(ROUTE_KEY);
        } catch (_error) {
          // The route is a convenience when storage is unavailable.
        }
      }

      async function loadCreateRoute() {
        const elements = createRouteElements();
        if (!elements.start) return;
        const version = ++loadVersion;
        setCreateRouteSurface('loading');
        let abandoned = false;
        const current = () => !abandoned && version === loadVersion;
        const manual = () => {
          if (!current()) return;
          elements.start.classList.add('hidden');
          setCreateRouteSurface('manual');
        };
        // Workspace loading must settle even if the catalogue or saved
        // route request never answers. Late replies cannot replace a choice.
        let timer;
        const timeout = new Promise(resolve => {
          timer = defer(() => {
            manual();
            abandoned = true;
            resolve();
          }, ROUTE_TIMEOUT_MS);
          loadTimer = timer;
        });
        const restore = async () => {
          try {
            const catalog = route.catalog || await (await fetch('/api/workflows')).json();
            if (!current()) return;
            route.catalog = catalog;
            context.renderCapabilityTour?.();
            const restoration = workflow.restoreRoute(readSavedRoute());
            Object.assign(route, restoration.state);
            if (restoration.action === 'skip') {
              renderSkippedRoute();
            } else if (restoration.action === 'resolve') {
              await applyCreateRoute({ silent: true, isCurrent: current, keepSettings: route.purpose === null });
            } else {
              renderCreateRoute();
            }
          } catch (_error) {
            manual();
          }
        };
        await Promise.race([restore(), timeout]);
        cancelTimer(timer);
        if (loadTimer === timer) loadTimer = null;
      }

      /* The start cards in the order of the list the strip is drawn from
         (create-workspace.js START_DOORS): the server's paths, and the flat
         world's door, a start of its own with no route or purpose whose
         sheet builds it (flat-world-create.js), experimental, so Everything
         only. A path the list does not know yet still gets its card. */
      const FLAT_CARD = Object.freeze({
        name: 'A flat world|start',
        summary: 'A flat map that is the whole world, with its own sun, winds and seasons and no planet behind it.',
        detail: 'Experimental',
      });
      function startCards(paths) {
        const doors = globalThis.AtlasCreateWorkspace?.START_DOORS || [];
        const cards = [];
        for (const door of doors) {
          const row = door.id === 'ringworld' ? { ...door, name: 'Ringworld',
            summary: 'The inner belt wraps from east to west. Its two rims bound the map.', detail: '' }
            : door.id === 'planet_ring' ? { ...door, name: door.label, summary: door.note, detail: '' }
            : door.id === 'torus' ? { ...door, name: 'Doughnut planet',
              summary: 'A torus-shaped planet: its map wraps round the hole and round the tube, with gravity, days and sunlight from its shape and spin.', detail: '' }
            : door.door ? { ...door, ...FLAT_CARD } : paths.find(path => path.id === door.id);
          if (row) cards.push(row);
        }
        return cards.concat(paths.filter(path => !doors.some(door => door.id === path.id)));
      }

      function renderCreateRoute() {
        const elements = createRouteElements();
        if (!elements.start || !route.catalog) return;
        const question = workflow.questionModel(route, route.catalog);
        setCreateRouteSurface('asking');
        elements.start.classList.remove('hidden');
        elements.route?.classList.add('hidden');
        if (elements.eyebrow) elements.eyebrow.textContent = question.eyebrow;
        elements.question.removeAttribute?.('data-i18n');
        elements.eyebrow?.removeAttribute?.('data-i18n');
        elements.question.textContent = question.question;
        elements.note.textContent = question.note;
        const resume = node('create-start-resume');
        if (resume) resume.hidden = !draft;
        const skip = elements.skip;
        skip.removeAttribute?.('data-i18n');
        skip.textContent = question.backVisible ? t('Use standard settings') : t('Skip — I know what I want');
        elements.back.classList.toggle('hidden', !question.backVisible);
        // The path already chosen while its purpose is asked, so the strip
        // can show that route as the one being set up.
        elements.tab.dataset.createAskingPath = question.backVisible
          ? String(route.path || '') : '';
        elements.tab.dataset.createQuestion = elements.start.dataset.createQuestion = question.backVisible
          ? 'purpose' : 'path';
        // Marked, so a language chosen after they are drawn says them too.
        // The ways in follow the list Create's strip is drawn from.
        const rows = question.backVisible ? question.rows : startCards(question.rows);
        const cards = rows.map((row, index) => {
          const other = !question.backVisible && index >= 4;
          const heading = other && index === 4
            ? `<h3 class="eyebrow">${escapeHtml(t('World shapes & other starts'))}</h3>` : '';
          const name = other ? ({flat: 'Flat world', deep_time: 'Deep Time'})[row.id] || row.name : row.name;
          const door = row.door
            ? `data-route-door="${escapeHtml(row.id)}" ${row.depth ? `data-depth="${escapeHtml(row.depth)}"` : ''}`
            : `data-route-choice="${escapeHtml(row.id)}"`;
          return `
          ${heading}<button type="button" class="create-choice" ${other ? 'data-other-start' : ''} data-tip="${escapeHtml(t(row.summary))}" ${door}>
            <strong data-i18n="${escapeHtml(name)}">${escapeHtml(t(name))}</strong>
            <span data-i18n="${escapeHtml(row.summary)}">${escapeHtml(t(row.summary))}</span>
            ${question.backVisible && row.detail ? `<small class="purpose-output" data-i18n="${escapeHtml(row.detail)}">${escapeHtml(t(row.detail))}</small>` : ''}
          </button>`;
        });
        elements.choices.innerHTML = cards.join('');
        if (question.backVisible) {
          skip.insertAdjacentHTML?.('afterbegin', '<svg class="icon" aria-hidden="true"><use href="#i-settings"/></svg>');
          elements.choices.append?.(skip);
        } else {
          node('create-start-earth')?.before(skip);
        }
        elements.start.scrollTop = 0;
        if (elements.tab.classList?.contains('active')) {
          elements.tab.scrollTop = 0;
          const last = !question.backVisible && draft
            ? elements.choices.querySelector?.(`[data-route-choice="${draft.path || 'generate'}"]`) : null;
          (last || elements.question).focus?.({ preventScroll: true });
          last?.scrollIntoView?.({ block: 'nearest' });
        }
      }

      async function applyCreateRoute(options = {}) {
        const elements = createRouteElements();
        const request = ++revision;
        const params = new URLSearchParams({
          path: route.path || '',
          purpose: route.purpose || '',
        });
        let resolved = null;
        try {
          const response = await fetch(`/api/workflows?${params}`);
          resolved = (await response.json()).resolved;
        } catch (_error) {
          resolved = null;
        }
        if (request !== revision || (options.isCurrent && !options.isCurrent())) return null;
        if (!resolved) {
          if (options.silent) {
            elements.start?.classList.add('hidden');
            setCreateRouteSurface('manual');
            return null;
          }
          if (elements.note) {
            elements.note.textContent = t('That answer could not be applied. Try again, or skip.');
          }
          return null;
        }

        if (options.keepSettings) {
          resolved = { ...resolved, purpose: { id: '', name: 'Set up by hand' },
            explanation: [t('Nothing has been set for you: check the gear and Advanced settings.')] };
        }
        const controls = workflow.resolvedControls(
          resolved, { silent: options.silent });
        const atlasToggle = node('header-atlas');
        if (!options.keepSettings && atlasToggle && atlasToggle.checked !== controls.atlas) {
          atlasToggle.checked = controls.atlas;
          atlasToggle.dispatchEvent(new EventClass(
            'change', { bubbles: true }));
        }
        if (!options.silent && !options.keepSettings) {
          const tierRadio = doc?.querySelector?.(
            `input[name="header-tier"][value="${controls.tier}"]`);
          if (tierRadio && !tierRadio.checked) {
            tierRadio.checked = true;
            tierRadio.dispatchEvent(new EventClass(
              'change', { bubbles: true }));
          }
        }
        context.syncGenerationAction?.();
        if (!options.keepSettings && Object.keys(resolved.overrides || {}).length) {
          await context.loadSettingsSchema?.({ values: resolved.overrides });
        }

        if (request !== revision || (options.isCurrent && !options.isCurrent())) return null;
        draft = null;
        saveRoute({ path: route.path, purpose: route.purpose });
        elements.start?.classList.add('hidden');
        elements.route?.classList.remove('hidden');
        setCreateRouteSurface('resolved', resolved);
        elements.title.textContent = routeTitle(resolved);
        elements.detail.textContent = resolved.explanation.join(' ');
        context.renderCreateContractInputs?.();
        elements.steps.innerHTML = (resolved.steps || []).map(step => `
          <button type="button" class="route-step"
                  data-route-step="${escapeHtml(step.tab)}"
                  data-route-element="${escapeHtml(step.element || '')}"
                  aria-label="${escapeHtml(t('Go to {place}', { place: step.label }))}"
                  ><span aria-hidden="true">→</span>${
                    escapeHtml(step.label)}</button>`).join('');
        elements.route?.setAttribute(
          'data-just-set', options.silent ? 'false' : 'true');
        context.loadCreationChecklist?.();
        if (!options.silent && options.revealNext !== false && resolved.next_action) {
          const next = resolved.next_action;
          defer(() => {
            // A shell that hosts the next action on this sheet keeps it here.
            if (request !== revision) return;
            if (context.claimCreateNextAction?.(next, resolved) === true) return;
            context.switchTab?.(next.tab);
            context.revealControl?.(next.element);
          }, 0);
        }
        return resolved;
      }

      // A region or a disc has no purpose of its own to name.
      function routeTitle(resolved) {
        return (workflow.PURPOSELESS_PATHS || []).includes(resolved.path.id)
          ? t(resolved.path.name)
          : `${t(resolved.path.name)} · ${t(resolved.purpose.name)}`;
      }

      /* The route's title is live text, not a data-i18n node: say it again
         in the language the author just switched to (it stayed English). */
      function resayRoute() {
        if (route.surfaceMode === 'asking') { renderCreateRoute(); return; }
        const title = createRouteElements().title;
        if (!title) return;
        if (route.surfaceMode === 'resolved' && route.resolved?.path) {
          title.textContent = routeTitle(route.resolved);
        } else if (route.surfaceMode === 'manual') {
          title.textContent = t('Set up by hand');
        }
      }

      function renderSkippedRoute() {
        const elements = createRouteElements();
        elements.start?.classList.add('hidden');
        elements.route?.classList.remove('hidden');
        if (elements.title) elements.title.textContent = t('Set up by hand');
        if (elements.detail) {
          elements.detail.textContent = t('Nothing has been set for you: check the gear and Advanced settings.');
        }
        if (elements.steps) elements.steps.innerHTML = '';
        setCreateRouteSurface('manual');
        context.renderCreateContractInputs?.();
      }

      function openCreateRouteChooser(path = '') {
        if (!route.catalog) return false;
        revision++;
        if (['manual', 'resolved'].includes(route.surfaceMode)) {
          draft = { path: route.path, purpose: route.purpose, stage: route.stage,
            mode: route.surfaceMode, resolved: route.resolved };
        }
        Object.assign(route, path ? { path, purpose: null, stage: 'purpose' } : workflow.changeRoute(route));
        renderCreateRoute();
        return true;
      }

      function resumeDraft() {
        if (!draft) return false;
        const { mode, resolved, ...saved } = draft;
        revision++;
        draft = null;
        Object.assign(route, saved);
        const elements = createRouteElements();
        elements.start.classList.add('hidden');
        elements.route?.classList.remove('hidden');
        setCreateRouteSurface(mode, resolved);
        resayRoute();
        context.renderCreateContractInputs?.();
        elements.change?.focus?.();
        return true;
      }

      function openSearchPurpose() {
        if (route.purpose || !route.catalog) return false;
        const transition = workflow.chooseRoute({ ...route, stage: 'path' }, 'generate');
        Object.assign(route, transition.state);
        renderCreateRoute();
        createRouteElements().choices?.querySelector('button')?.focus();
        return true;
      }

      function skipCreateRoute() {
        revision++;
        draft = null;
        Object.assign(route, workflow.skipRoute());
        saveRoute({ path: route.path, purpose: route.purpose });
        renderSkippedRoute();
        context.loadCreationChecklist?.();
      }

      /* Answer the route's current question from elsewhere in the desk.
         Only a question still being asked is answered: a resolved or
         skipped route is the author's, and a card click never resets it. */
      async function chooseRoute(choice, button = null) {
        if (!choice || route.surfaceMode !== 'asking') return false;
        const transition = workflow.chooseRoute(
          route, String(choice), { purpose: readSavedRoute()?.purpose });
        Object.assign(route, transition.state);
        if (!transition.resolve) {
          renderCreateRoute();
          return true;
        }
        const apply = async () => {
          if (route.path === 'generate' && state.terrainImportUpload
              && !await context.leaveImportDraft?.()) return null;
          return applyCreateRoute();
        };
        const result = button ? await trackWork(apply, {control: button, notice: false}) : await apply();
        // A failed one-click path still shows the path question.
        if (!result && route.surfaceMode === 'asking'
            && node('create-start')?.dataset.createQuestion === 'path') route.stage = 'path';
        return Boolean(result);
      }

      function setupCreateRoute() {
        if (initialized) return true;
        const elements = createRouteElements();
        if (!elements.start) return false;
        initialized = true;
        listen(elements.choices, 'click', async event => {
          if (event.target.closest?.('[data-route-door="planet_ring"]')) {
            globalThis.AtlasRingworldCreate?.open(null, 'planet_ring');
            return;
          }
          if (event.target.closest?.('[data-route-door="ringworld"]')) {
            globalThis.AtlasRingworldCreate?.open();
            return;
          }
          if (event.target.closest?.('[data-route-door="torus"]')) {
            globalThis.AtlasTorusCreate?.open();
            return;
          }
          if (event.target.closest?.('[data-route-door="flat"]')) {
            node('btn-flat-world')?.click();
            return;
          }
          const button = event.target.closest?.('[data-route-choice]');
          if (!button) return;
          await chooseRoute(button.dataset.routeChoice, button);
        });
        listen(elements.back, 'click', () => {
          revision++;
          Object.assign(route, workflow.backRoute(route));
          renderCreateRoute();
        });
        listen(context.window, 'atlas:interface-language-changed', resayRoute);
        const workspace = () => globalThis.AtlasCreateWorkspaceController;
        const start = () => openCreateRouteChooser();
        const manual = async () => {
          if (state.terrainImportUpload && !await context.leaveImportDraft?.()) return;
          skipCreateRoute();
          return workspace()?.startAtFirstStep?.({ section: 'story' });
        };
        listen(elements.skip, 'click', () => {
          // Skipping the purpose must not turn an import or a drawing into Generate.
          if (route.stage === 'purpose' && route.path !== 'generate') {
            // A blank purpose requests the path's mechanics without recording
            // the server's fallback campaign as the author's choice.
            route.purpose = null;
            return trackWork(() => applyCreateRoute({ keepSettings: true }), {control: elements.skip, notice: false});
          }
          return manual();
        });
        listen(node('create-start-resume'), 'click', resumeDraft);
        listen(node('create-step-start'), 'click', start);
        listen(node('create-change-purpose'), 'click', () => openCreateRouteChooser('generate'));
        listen(elements.change, 'click', start);
        listen(elements.tab, 'keydown', event => {
          if (event.key !== 'Escape' || event.defaultPrevented || route.surfaceMode !== 'asking'
              || !elements.start.contains(event.target)) return;
          event.preventDefault();
          event.stopPropagation();
          if (route.stage === 'purpose') elements.back.click();
          else if (!resumeDraft()) elements.start.querySelector('[data-open-start-screen]')?.click();
        });
        listen(elements.tab, 'click', event => {
          if (route.surfaceMode === 'asking' && event.target.closest?.('li[data-create-step] > button')) {
            skipCreateRoute();
          }
          const button = event.target.closest?.('[data-route-step]');
          if (!button) return;
          context.switchTab?.(button.dataset.routeStep);
          context.revealControl?.(button.dataset.routeElement);
        });
        const why = node('create-route-why');
        listen(why, 'click', () => {
          const detail = node('create-route-detail');
          if (!detail) return;
          const showing = detail.hidden;
          detail.hidden = !showing;
          why.setAttribute('aria-expanded', String(showing));
          why.textContent = showing ? t('Hide explanation') : t('Why this route');
        });
        return true;
      }

      function dispose() {
        revision++;
        removeListeners.splice(0).forEach(remove => remove());
        loadVersion += 1;
        pendingTimers.forEach(timer => cancel(timer));
        pendingTimers.clear();
        loadTimer = null;
        initialized = false;
      }

      return Object.freeze({
        route,
        skipped: workflow.SKIPPED,
        routeTimeoutMs: ROUTE_TIMEOUT_MS,
        createRouteElements,
        clearDomesticationIntent,
        reconcileDomesticationIntent,
        setCreateRouteSurface,
        readSavedRoute,
        saveRoute,
        loadCreateRoute,
        renderCreateRoute,
        applyCreateRoute,
        chooseRoute,
        renderSkippedRoute,
        resayRoute,
        openCreateRouteChooser,
        resumeDraft,
        openSearchPurpose,
        skipCreateRoute,
        setupCreateRoute,
        dispose,
      });
    }

    return { create };
  }));

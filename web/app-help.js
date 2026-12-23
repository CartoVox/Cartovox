/* Application help composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppHelp = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const CAPABILITY_TOUR_KEY = 'cartovox.capabilityTourDismissed.v1';
    // The tutorial in progress (guided-tutorial.js owns it); here only its
    // presence is read, to show Help's Resume the tutorial.
    const TUTORIAL_PROGRESS_KEY = 'cartovox.tutorialProgress.v1';
    // The guide's words in the reader's language (web/interface-language.js);
    // each task's label and summary (world/workflows.py) are catalog messages.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(environment) {
      const { InteractionState, actions, services, state } = environment;

      function revealControl(elementId) {
        if (!elementId) return;
        // Deferred: the tab has only just been switched, so nothing in it has been
        // laid out yet and every box would measure zero — which sent the walk below
        // all the way up to the section and scrolled nowhere useful.
        //
        // A timeout rather than requestAnimationFrame, because rAF does not run at
        // all while the window is hidden. In a minimised desktop shell or a
        // background tab the step would have done nothing until the author came
        // back, which is worse than doing it a millisecond late.
        window.setTimeout(() => {
          const target = document.getElementById(elementId);
          if (!target) return;

          // Create shows one step's stage at a time; open the one holding it.
          window.AtlasCreateWorkspaceController?.revealStageOf?.(target);

          // Advanced settings shows one group at a time, Recipes being one of
          // them. Revealing a control means showing the group it is in; otherwise
          // the walk below measures a display:none box and gives up.
          if (document.getElementById('settings-recipes')?.contains(target)) {
            services.advancedSettingsDomain.showGroup('recipes');
          } else {
            const group = target.closest?.('#settings-body [data-settings-group]');
            if (group) services.advancedSettingsDomain.showGroup(group.dataset.settingsGroup);
          }

          // Open every collapsed disclosure between here and the page.
          for (let node = target.parentElement; node; node = node.parentElement) {
            if (node.tagName === 'DETAILS' && !node.open) node.open = true;
            if (node.tagName === 'MAIN' || node.id === 'app') break;
          }

          // Walk out to the first ancestor that actually occupies space.
          let visible = target;
          while (visible && visible.getBoundingClientRect().height === 0
                 && visible.parentElement && visible.tagName !== 'SECTION') {
            visible = visible.parentElement;
          }
          if (!visible || visible.tagName === 'SECTION') return;

          visible.scrollIntoView({ block: 'center', behavior: 'smooth' });
          visible.classList.add('route-highlight');
          setTimeout(() => visible.classList.remove('route-highlight'), 2200);
          const focusable = (typeof target.focus === 'function'
                             && target.getBoundingClientRect().height > 0)
            ? target
            : visible.querySelector('input:not([type=file]), select, textarea, button')
              || visible;
          if (focusable && typeof focusable.focus === 'function') {
            focusable.focus({ preventScroll: true });
          }
        }, 0);
      }

      function capabilityTourTasks() {
        const tasks = services.createRoute.catalog?.capability_tour || [];
        // The requested tour can reveal a hidden tool. Keep passive
        // suggestions limited to the current workspace profile.
        if (services.capabilityTour.requested) return tasks;
        return tasks.filter(task => !services.surfaceDepthDomain?.hidesTool?.(task.element)
          && !services.surfaceDepthDomain?.hidesCodexView?.(task.codex_view));
      }

      function capabilityTourIsSuppressed() {
        const create = document.getElementById('tab-explorer');
        // Two pieces of onboarding at once is one too many. The welcome explains
        // what CartoVox is; this card only says where a control lives, and it can
        // wait until the reader has finished reading.
        if (services.firstRunTourDomain?.isOpen()) return true;
        return Boolean(create?.classList.contains('active')
          && ['loading', 'asking'].includes(create.dataset.createRouteState));
      }

      function renderCapabilityTourCard() {
        const panel = document.getElementById('capability-tour');
        const tasks = capabilityTourTasks();
        if (!panel) return;
        const visible = services.capabilityTour.requested && tasks.length
          && !capabilityTourIsSuppressed();
        panel.classList.toggle('hidden', !visible);
        panel.setAttribute('aria-hidden', String(!visible));
        if (!visible) return;

        services.capabilityTour.index = Math.max(0, Math.min(
          services.capabilityTour.index, tasks.length - 1));
        const task = tasks[services.capabilityTour.index];
        document.getElementById('capability-tour-progress').textContent =
          t('{number} of {count}', { number: services.capabilityTour.index + 1, count: tasks.length });
        document.getElementById('capability-tour-task').textContent = t(task.label);
        const needsWorld = Boolean(task.requires_world && !state.activeWorldId);
        document.getElementById('capability-tour-summary').textContent = t(task.summary);
        const back = document.getElementById('capability-tour-back');
        const go = document.getElementById('capability-tour-go');
        const next = document.getElementById('capability-tour-next');
        InteractionState?.setDisabled(
          back, services.capabilityTour.index === 0,
          'You are already at the first task in this guide.');
        if (go) go.textContent = needsWorld
          ? (state.savedWorlds.length ? t('Open a world first') : t('Create a world first'))
          : t('Show me');
        if (next) next.textContent = services.capabilityTour.index === tasks.length - 1
          ? t('Done') : t('Next');
        placeCapabilityTour(task.element);
      }

      function composeUntriedToolsDomain() {
        return window.AtlasUntriedTools?.create({
          window,
          document,
          storage: (() => { try { return window.localStorage; } catch (_error) { return null; } })(),
          tasks: () => capabilityTourTasks(),
          go: taskId => goToCapabilityTask(taskId),
          hasWorld: () => Boolean(state.activeWorldId),
          suppressed: () => Boolean(services.firstRunTourDomain?.isOpen()
            || !document.getElementById('capability-tour')?.classList.contains('hidden')),
        });
      }

      function renderCapabilityTour() {
        renderCapabilityTourCard();
        services.untriedToolsDomain?.render();
      }

      function dismissCapabilityTour() {
        services.capabilityTour.requested = false;
        try { localStorage.setItem(CAPABILITY_TOUR_KEY, 'true'); }
        catch (_error) { /* dismissal is only a convenience */ }
        const held = document.getElementById('capability-tour')?.contains?.(document.activeElement);
        renderCapabilityTour();
        // Help starts it again, so the keyboard goes back there.
        if (held) document.querySelector('#app [data-open-manual]')?.focus({ preventScroll: true });
      }

      function prepareCapabilityTask(task) {
        if (task.prepare === 'map_views') {
          // Selecting the view put the map on screen but left the author in front
          // of a map with no idea where it had come from. These steps name seven
          // and nine maps each; the answer to "where are those" is the library
          // they are listed in, so open it and land there.
          actions.setMapLibraryOpen(true, { persist: false });
          const viewId = (task.map_views || []).find(id =>
            state.mapCatalog.some(view => view.id === id && view.available));
          if (viewId) actions.selectMapView(viewId);
        }
        if (task.prepare === 'tools_menu') {
          const menu = document.getElementById('map-tools-menu');
          if (menu) menu.open = true;
        }
        if (task.prepare === 'codex_view') {
          // Routing to the workspace is not the same as arriving at the page. The
          // tour landed on the Dossier's Overview and left the author to find Lands
          // themselves, which is the discoverability problem it exists to solve.
          actions.openCodexView(task.codex_view || 'overview');
        }
        if (task.prepare === 'export_menu') {
          document.getElementById('export-dropdown-menu')?.classList.remove('hidden');
        }
        if (task.prepare === 'render_studio') {
          const studio = document.getElementById('render-studio');
          if (studio) studio.open = true;
        }
      }

      function goToCapabilityPrerequisite() {
        actions.switchTab('archive');
        window.setTimeout(() => {
          const target = document.querySelector(
            '#archive-grid [data-ui-action="open-world"]')
            || document.querySelector('#tab-archive [data-open-tab="explorer"]');
          if (!target) return;
          target.scrollIntoView({ block: 'center', behavior: 'smooth' });
          target.classList.add('route-highlight');
          setTimeout(() => target.classList.remove('route-highlight'), 2200);
          target.focus({ preventScroll: true });
        }, 0);
      }

      function placeCapabilityTour(elementId) {
        const panel = document.getElementById('capability-tour');
        if (!panel || panel.classList.contains('hidden')) return;
        const placement = window.AtlasGuidePlacement;
        const target = elementId && document.getElementById(elementId);
        const rect = target?.getBoundingClientRect?.();
        // A left corner stands beside the workspace rail, not over it.
        const inset = placement?.insetFor?.(document);
        if (inset) panel.style.setProperty('--guide-left', `${inset.left}px`);
        const card = panel.getBoundingClientRect();
        // The map dock is always in the bottom-right corner this card used to be
        // pinned to, so it is kept clear on every step, not only the ones that
        // point at it -- and on a step that points at nothing.
        const dock = document.querySelector('.map-hud')?.getBoundingClientRect();
        // A menu the step opened -- the dock's Tools grid, the Export menu --
        // stands above the dock, outside its box, so the card sat on the very
        // tools it was describing. Each open one is kept clear too.
        const menus = [...(document.querySelectorAll?.(
          '#map-tools-menu[open] > :not(summary), #export-dropdown-menu:not(.hidden)') || [])]
          .map(menu => menu.getBoundingClientRect());
        const viewport = { width: window.innerWidth, height: window.innerHeight };
        if (!placement || !rect || (!rect.width && !rect.height)) {
          panel.dataset.corner = placement
            ? placement.bestCorner({ width: card.width, height: card.height }, [dock, ...menus], viewport, inset).corner
            : 'bottom-right';
          panel.classList.remove('is-stood-aside');
          return;
        }
        const chosen = placement.bestCorner(
          { width: card.width, height: card.height }, [rect, dock, ...menus], viewport, inset);
        panel.dataset.corner = chosen.corner;
        // A target as big as the workspace -- the map itself, an open library --
        // cannot be dodged by moving a card around inside it. Thin the card out
        // instead of pretending it is out of the way; hovering restores it.
        panel.classList.toggle('is-stood-aside', !chosen.clear);
      }

      function goToCapabilityTask(taskId) {
        const task = services.createRoute.catalog?.capability_tour?.find(row => row.id === taskId);
        if (!task) return;
        if (task.requires_world && !state.activeWorldId) {
          goToCapabilityPrerequisite();
          return;
        }
        // A shell that hosts this control on its own sheet takes the author there
        // instead. The Create workspace moved the existing-map door and the blank
        // canvas out of Advanced settings, so the tab the task was catalogued
        // under is no longer where the author would find them.
        if (window.AtlasCreateWorkspaceController?.claimCapabilityTask?.(task)
            === true) {
          return;
        }
        actions.switchTab(task.tab);
        // Let tab navigation and its document-level click handlers settle first;
        // otherwise the Export menu is immediately closed by the click that asked
        // to open it.
        window.setTimeout(() => {
          const depth = services.surfaceDepthDomain;
          const row = window.AtlasSurfaceRegistry?.forElement(task.element);
          if (row) depth?.revealEntry?.(row.id);
          if (task.codex_view) depth?.revealEntry?.(`codex:${task.codex_view}`);
          prepareCapabilityTask(task);
          revealControl(task.element);
          // Once, so the card moves with the step, and again after the reveal has
          // finished scrolling, when the target is finally where it will stay.
          placeCapabilityTour(task.element);
          window.setTimeout(() => placeCapabilityTour(task.element), 520);
        }, 0);
      }

      /* --- the guided tutorials -------------------------------------------
         guided-tutorial.js loads on the first press of a [data-start-tutorial]
         control (Help, the welcome, the palette, the desktop Help menu), so
         the Library never pays for it. "resume" carries on where the reader
         closed it. */
      let tutorial = null;

      function renderTutorialResume() {
        let saved = null;
        try { saved = localStorage?.getItem?.(TUTORIAL_PROGRESS_KEY); }
        catch (_error) { saved = null; }
        document.querySelectorAll('[data-resume-tutorial]').forEach(control => {
          control.hidden = !saved;
        });
        renderFocusTour();
      }

      /* Help's "Tour for my focus": the minute's tour of the workspace focus
         put first (guided-tutorial.js). Everything puts nothing first, so
         there is none to offer. */
      const currentFocus = () => window.AtlasWorkspaceFocus?.instance?.current?.() || 'everything';
      function renderFocusTour() {
        const none = currentFocus() === 'everything';
        document.querySelectorAll('[data-focus-tour]').forEach(control => {
          control.hidden = none;
        });
      }

      async function openTutorial(id) {
        actions.setManualOpen(false);
        await services.workspaceAssets.ensure('tutorial');
        tutorial ||= window.CartoVoxTutorial.create({
          document,
          window,
          storage: localStorage,
          state: () => state,
          go: tab => actions.switchTab(tab),
          selectMapView: view => actions.selectMapView(view),
          onProgress: renderTutorialResume,
        });
        if (id === 'resume') tutorial.resume();
        else if (id === 'focus') {
          const tour = window.CartoVoxTutorial.focusTour(currentFocus());
          if (tour) tutorial.start(tour);
        } else tutorial.start(id);
      }

      function setupGuidedTutorials() {
        // What's new (whats-new.js, on demand): Help, the palette, the
        // desktop Help menu and the title screen ask for it this way. Help's
        // button names the version its cards are written for, said through
        // t() and marked live so a language change says it again.
        const edition = window.CartoVoxFirstRunTour?.WHATS_NEW_EDITION;
        if (edition) {
          for (const button of document.querySelectorAll('#manual-modal [data-open-whats-new]')) {
            button.removeAttribute('data-i18n');
            button.setAttribute('data-i18n-live', '');
            button.textContent = t('What’s new in {version}', { version: edition });
          }
        }
        document.addEventListener('click', event => {
          const control = event.target.closest?.('[data-open-whats-new]');
          if (!control) return;
          event.preventDefault();
          actions.setManualOpen(false);
          actions.openWhatsNew().catch(error => {
            InteractionState?.notify?.(document, {
              kind: 'failed', title: t('What’s new could not open'), detail: error.message });
          });
        });
        // Story canvases (story-canvas.js, on demand): Play, Write and the
        // palette open them this way. A campaign's player mode opens the
        // player view only.
        document.addEventListener('click', event => {
          const control = event.target.closest?.('[data-open-story-canvas]');
          if (!control) return;
          event.preventDefault();
          const worldId = state.activeWorldId;
          if (!worldId) {
            InteractionState?.notify?.(document, { kind: 'failed', title: t('Open a world first') });
            return;
          }
          services.workspaceAssets.ensure('story-canvas').then(() => window.AtlasStoryCanvas.open({
            document,
            worldId,
            from: control.dataset.openStoryCanvas === 'write' ? 'write' : 'play',
            player: Boolean(state.campaignPlayerMode),
            openEntry: id => actions.openGazetteerEntry(id),
          })).catch(error => {
            InteractionState?.notify?.(document, {
              kind: 'failed', title: t('The story canvas could not open'), detail: error.message });
          });
        });
        document.addEventListener('click', event => {
          const control = event.target.closest?.('[data-start-tutorial]');
          if (!control) return;
          event.preventDefault();
          openTutorial(control.dataset.startTutorial || 'first-world').catch(error => {
            InteractionState?.notify?.(document, {
              kind: 'failed', title: t('The tutorial could not open'), detail: error.message });
          });
        });
        renderTutorialResume();
        window.addEventListener(window.AtlasWorkspaceFocus?.CHANGE_EVENT || 'atlas:workspace-focus-changed',
          renderFocusTour);
        window.addEventListener('atlas:preferences-changed', renderFocusTour);
      }

      function setupCapabilityTour() {
        setupGuidedTutorials();
        // The guided tour is summoned from Help, never floated over a first
        // session: the welcome sheet explains what CartoVox is, and a second card
        // in the corner was the most generic thing on the screen. The dismissal
        // key keeps its meaning (a tour the reader closed stays closed).
        services.capabilityTour.requested = false;
        services.untriedToolsDomain?.init();

        document.getElementById('capability-tour-dismiss')
          ?.addEventListener('click', dismissCapabilityTour);
        document.getElementById('capability-tour')?.addEventListener?.('keydown', event => {
          if (event.key !== 'Escape') return;
          event.stopPropagation();
          dismissCapabilityTour();
        });
        // A corner chosen for one window size is the wrong corner in another.
        window.addEventListener('resize', () => {
          const task = capabilityTourTasks()[services.capabilityTour.index];
          if (task) placeCapabilityTour(task.element);
        });
        document.getElementById('capability-tour-go')?.addEventListener('click', () => {
          const task = capabilityTourTasks()[services.capabilityTour.index];
          if (task) goToCapabilityTask(task.id);
        });
        document.getElementById('capability-tour-back')?.addEventListener('click', () => {
          services.capabilityTour.index -= 1;
          renderCapabilityTour();
        });
        document.getElementById('capability-tour-next')?.addEventListener('click', () => {
          if (services.capabilityTour.index >= capabilityTourTasks().length - 1) {
            dismissCapabilityTour();
            return;
          }
          services.capabilityTour.index += 1;
          renderCapabilityTour();
        });
        document.addEventListener('click', event => {
          const jump = event.target.closest('[data-capability-task]');
          if (!jump) return;
          event.preventDefault();
          goToCapabilityTask(jump.dataset.capabilityTask);
        });
        document.querySelectorAll('[data-start-capability-tour]').forEach(control => {
          control.addEventListener('click', () => {
            services.capabilityTour.index = 0;
            services.capabilityTour.requested = true;
            try { localStorage.removeItem(CAPABILITY_TOUR_KEY); }
            catch (_error) { /* restart still works for this session */ }
            actions.setManualOpen(false);
            renderCapabilityTour();
            // After the closing manual has given the focus back to its button.
            window.setTimeout?.(() => document.getElementById('capability-tour-go')?.focus?.({ preventScroll: true }), 50);
          });
        });
        // The styled chooser hides its file input inside a label. Make the tour's
        // keyboard destination activate the same picker as a pointer click.
        document.getElementById('heightfield-drop')?.addEventListener('keydown', event => {
          if (event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault();
          document.getElementById('terrain-heightfield-file')?.click();
        });
      }

      return {
        revealControl,
        capabilityTourTasks,
        capabilityTourIsSuppressed,
        renderCapabilityTourCard,
        composeUntriedToolsDomain,
        renderCapabilityTour,
        dismissCapabilityTour,
        prepareCapabilityTask,
        goToCapabilityPrerequisite,
        placeCapabilityTour,
        goToCapabilityTask,
        setupCapabilityTour,
      };
    }
    return { create };
}));

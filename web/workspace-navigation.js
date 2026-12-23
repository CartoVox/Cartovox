/* CartoVox workspace, panel, and Help navigation controller. */
(function attachAtlasWorkspaceNavigation(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceNavigation = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function workspaceNavigationModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const WORLD_PANEL_COLLAPSE_KEY = 'cartovox.worldPanelCollapsed';
    const DESKTOP_WELCOME_KEY = 'cartovox.desktopWelcomeVersion';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      const HTMLElementClass = context.HTMLElement;
      const requestFrame = context.requestAnimationFrame || (callback => callback());
      const schedule = context.setTimeout || (callback => callback());
      const onPlanetResize = context.onPlanetResize || (() => {});
      const syncLoreOverlay = context.syncLoreOverlay || (() => {});
      const closeCompactWorldPanels =
        context.closeCompactWorldPanelsAfterNavigation || (() => {});
      const renderCapabilityTour = context.renderCapabilityTour || (() => {});
      const syncMapOverlays = context.syncMapOverlays || (() => {});
      const loadAtlasPlates = context.loadAtlasPlates || (() => {});
      const loadGallery = context.loadGallery || (() => {});
      const relayoutAtlasPlate = context.relayoutAtlasPlate || (() => {});
      const loadTravelLab = context.loadTravelLab || (() => {});
      const loadCampaigns = context.loadCampaigns || (() => {});
      const loadHistoricalMap = context.loadHistoricalMap || (() => {});
      const loadManuscript = context.loadManuscript || (() => {});
      const flushManuscript = context.flushManuscript || (() => {});
      const restoreSettingsDraft = context.restoreSettingsDraft || (() => {});
      const renderActiveCodexView = context.renderActiveCodexView || (() => {});
      const loadArchive = context.loadArchive || (() => {});
      const loadWorldIntoStudio = context.loadWorldIntoStudio || (() => {});
      const loadRegionalProjects = context.loadRegionalProjects || (() => {});
      // Scenes and Settlement Studio load (and unload) their frames as their
      // tabs come and go (embedded-pages.js).
      const onTabShown = context.onTabShown || (() => {});
      const ownedListeners = [];
      let initialized = false;
      let manualReturnFocus = null;
      let manualBeforeSearch = null;
      let navigationIntent = 0;
      const primaryTransitions = new WeakMap();

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function setWorldPanelCollapsed(collapsed, options = {}) {
        const isCollapsed = Boolean(collapsed);
        state.worldPanelCollapsed = isCollapsed;
        elements.studioLayout?.classList.toggle(
          'world-panel-collapsed', isCollapsed);
        if (elements.btnToggleWorldPanel) {
          const label = isCollapsed ? t('Show panel') : t('Hide panel');
          const said = isCollapsed ? t('Show panel: world details and globe') : t('Hide panel: world details and globe');
          elements.btnToggleWorldPanel.setAttribute(
            'aria-expanded', String(!isCollapsed));
          elements.btnToggleWorldPanel.setAttribute(
            'aria-label', said);
          elements.btnToggleWorldPanel.title = said;
          const visibleLabel = elements.btnToggleWorldPanel.querySelector(
            '.world-panel-toggle-label');
          if (visibleLabel) visibleLabel.textContent = label;
        }
        if (options.persist !== false) {
          try {
            storage.setItem(WORLD_PANEL_COLLAPSE_KEY, String(isCollapsed));
          } catch (_error) { /* private browser modes may disable storage */ }
        }
        requestFrame(() => {
          onPlanetResize();
          // The map widens without a window resize, so marker geometry must be
          // registered against the plate's new screen position.
          syncLoreOverlay();
        });
      }

      function setupWorldPanel() {
        let collapsed = false;
        try {
          collapsed = storage.getItem(WORLD_PANEL_COLLAPSE_KEY) === 'true';
        } catch (_error) { /* use the visible default */ }
        setWorldPanelCollapsed(collapsed, { persist: false });
        listen(elements.btnToggleWorldPanel, 'click', () => {
          setWorldPanelCollapsed(!state.worldPanelCollapsed);
        });
      }

      function activatePrimaryTab(btn, prepared = false) {
        if (!prepared) {
          const intent = ++navigationIntent;
          state.primaryNavigationRevision = (state.primaryNavigationRevision || 0) + 1;
          const pending = context.prepareTab?.(btn.dataset.tab);
          if (pending?.then) {
            return pending.then(() => {
              if (intent === navigationIntent) activatePrimaryTab(btn, true);
            }).catch(error => context.onLoadError?.(error));
          }
        }
        const tabId = btn.dataset.tab;
        closeCompactWorldPanels(tabId);
        elements.tabs.forEach(tab => tab.classList.remove('active'));
        elements.tabViews.forEach(view => view.classList.remove('active'));

        btn.classList.add('active');
        const targetView = doc.getElementById(`tab-${tabId}`);
        const held = doc.activeElement;
        if (targetView) targetView.classList.add('active');
        if (doc.body?.dataset) doc.body.dataset.activeTab = tabId;
        onTabShown(tabId);
        // "Resume", "Back to World" and a link to the map leave the view they
        // stand in: the keyboard goes to the tab that is open now, once its
        // strip is shown, unless the view took it itself.
        const left = held?.closest?.('.tab-view');
        if (left && !left.classList.contains('active')) {
          schedule(() => {
            if (btn.classList.contains('active')
                && [held, doc.body, null].includes(doc.activeElement)) btn.focus?.({ preventScroll: true });
          }, 0);
        }

        if (tabId === 'studio') {
          schedule(onPlanetResize, 60);
          // A world can load while hidden; reconnect every map overlay once
          // the workspace has layout dimensions again.
          schedule(syncMapOverlays, 0);
        }
        if (tabId === 'atlas') {
          loadAtlasPlates();
          schedule(relayoutAtlasPlate, 80);
        }
        if (tabId === 'travel') loadTravelLab({ suggest: true });
        if (tabId === 'campaign') loadCampaigns();
        if (tabId === 'chronicle') loadHistoricalMap();
        if (tabId === 'manuscript') loadManuscript();
        else flushManuscript();
        if (tabId === 'explorer') restoreSettingsDraft();
        if (tabId === 'dossier') renderActiveCodexView();
        if (tabId === 'archive') loadArchive();
        if (tabId !== 'studio' && state.previewReturnWorldId) {
          const returnWorldId = state.previewReturnWorldId;
          state.previewReturnWorldId = null;
          loadWorldIntoStudio(returnWorldId, { restoreTab: false });
        }
        schedule(renderCapabilityTour, 0);
      }

      function setupTabs() {
        elements.tabs.forEach(btn => {
          listen(btn, 'click', () => {
            primaryTransitions.set(btn, activatePrimaryTab(btn));
          });
        });
      }

      /* A child workspace opened from a menu or a button in the view it
         replaces (Working maps from the World map's Tools, the gallery)
         hid the control that had focus, which leaves a keyboard author on
         the document. Focus goes to the new view's heading instead. Focus
         already on nothing (the app starting) is left alone. */
      function keepFocusInView(target, held) {
        if (!target || !held || held === doc.body || target.contains(held)) return;
        const left = held.closest?.('.tab-view');
        if (!left || left.classList.contains('active')) return;
        const heading = [...target.querySelectorAll('h1, h2')].find(node => node.getClientRects().length);
        const place = heading || target;
        if (!place.hasAttribute('tabindex')) place.setAttribute('tabindex', '-1');
        place.focus({ preventScroll: true });
      }

      function switchTab(tabId, options = {}) {
        const btn = doc.querySelector(
          `.tab-btn[data-tab="${tabId}"]`);
        if (btn) {
          btn.click();
          schedule(renderCapabilityTour, 0);
          return primaryTransitions.get(btn);
        }
        if (!options.prepared) {
          const intent = ++navigationIntent;
          state.primaryNavigationRevision = (state.primaryNavigationRevision || 0) + 1;
          const pending = context.prepareTab?.(tabId);
          if (pending?.then) {
            return pending.then(() => {
              if (intent === navigationIntent) return switchTab(tabId, {...options, prepared: true});
            }).catch(error => context.onLoadError?.(error));
          }
        }
        closeCompactWorldPanels(tabId);
        // Regional Projects, Settlement Studio and the gallery are child
        // workspaces, not primary lifecycle tabs, but preserve their parent
        // navigation cue.
        elements.tabs.forEach(button => button.classList.remove('active'));
        elements.tabViews.forEach(view => view.classList.remove('active'));
        const target = doc.getElementById(`tab-${tabId}`);
        const held = doc.activeElement;
        if (target) target.classList.add('active');
        if (doc.body?.dataset) doc.body.dataset.activeTab = tabId;
        onTabShown(tabId);
        keepFocusInView(target, held);
        // Settlement Studio and the GM table both belong to Scenes.
        if (tabId === 'empire') {
          doc.querySelector(
            '.tab-btn[data-tab="studio"]')?.classList.add('active');
          return;
        }
        if (tabId === 'settlement' || tabId === 'tabletop') {
          doc.querySelector(
            '.tab-btn[data-tab="scenes"]')?.classList.add('active');
          schedule(renderCapabilityTour, 0);
          return;
        }
        if (tabId === 'region-project') {
          doc.querySelector(
            '.tab-btn[data-tab="studio"]')?.classList.add('active');
          return options.refresh ? loadRegionalProjects({force: true}) : loadRegionalProjects();
        }
        // The gallery is the Library's child view; the Library workspace
        // has no tab strip, so nothing is highlighted and Back returns.
        if (tabId === 'gallery') {
          schedule(renderCapabilityTour, 0);
          return loadGallery();
        }
      }

      function setManualOpen(open) {
        const modal = elements.manualModal;
        if (!modal) return;
        if (open) {
          const topics = modal.querySelector?.('template[data-manual-tasks]');
          if (topics?.content) topics.replaceWith(topics.content.cloneNode(true));
          manualReturnFocus = doc.activeElement;
          modal.classList.remove('hidden');
          modal.setAttribute('aria-hidden', 'false');
          modal.querySelector('[data-close-manual]')?.focus();
          return;
        }
        modal.classList.add('hidden');
        modal.setAttribute('aria-hidden', 'true');
        // The manual opens whole next time.
        findInManual('');
        if (state.desktopWelcomePending && state.desktopInfo?.version) {
          storage.setItem(DESKTOP_WELCOME_KEY, state.desktopInfo.version);
          state.desktopWelcomePending = false;
        }
        if (typeof HTMLElementClass === 'function'
            && manualReturnFocus instanceof HTMLElementClass) {
          manualReturnFocus.focus();
        }
        manualReturnFocus = null;
      }

      /* Find in the manual. A block that does not mention every word typed
         folds away (a list or tour with nothing left folds with it), the
         words are marked where the browser has the CSS Custom Highlight API
         (no text is rewritten), and a line says how many sections match. */
      const MANUAL_BLOCKS = '.manual-intro, .manual-workspace-tour > article, '
        + '.manual-workflow > li, .manual-section, .manual-limits, .manual-task-index > article';
      const foldText = value => String(value || '').normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
      const uiT = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      function markManual(blocks, terms) {
        const registry = globalThis.CSS?.highlights;
        const HighlightClass = globalThis.Highlight;
        if (!registry || typeof HighlightClass !== 'function') return;
        registry.delete('manual-search');
        if (!terms.length || typeof doc.createTreeWalker !== 'function') return;
        const ranges = [];
        for (const block of blocks) {
          const walker = doc.createTreeWalker(block, 4 /* NodeFilter.SHOW_TEXT */);
          for (let text = walker.nextNode(); text; text = walker.nextNode()) {
            const lower = text.data.toLocaleLowerCase();
            for (const term of terms) {
              for (let at = lower.indexOf(term); at >= 0 && ranges.length < 400;
                at = lower.indexOf(term, at + term.length)) {
                const range = doc.createRange();
                range.setStart(text, at);
                range.setEnd(text, at + term.length);
                ranges.push(range);
              }
            }
          }
        }
        if (ranges.length) registry.set('manual-search', new HighlightClass(...ranges));
      }

      function findInManual(query) {
        const modal = elements.manualModal;
        const input = modal?.querySelector?.('#manual-search');
        const count = modal?.querySelector?.('#manual-search-count');
        if (!input || typeof modal.querySelectorAll !== 'function') return 0;
        if (input.value !== query) input.value = query;
        const terms = foldText(query).trim().split(/\s+/).filter(Boolean);
        const body = modal.querySelector('.manual-body');
        if (terms.length && body) {
          if (!manualBeforeSearch) {
            manualBeforeSearch = {
              top: body.scrollTop,
              groups: [...body.querySelectorAll('.manual-more, .manual-task-index')].map(group => [group, group.open]),
            };
          }
          body.scrollTop = 0;
        }
        const blocks = Array.from(modal.querySelectorAll(MANUAL_BLOCKS));
        const shown = blocks.filter(block => {
          const hit = terms.every(term => foldText(block.textContent).includes(term));
          block.classList.toggle('is-find-miss', !hit);
          return hit;
        });
        for (const group of modal.querySelectorAll('.manual-workspace-tour, .manual-workflow, .manual-grid')) {
          const left = Array.from(group.children).some(child => !child.classList.contains('is-find-miss'));
          group.classList.toggle('is-find-miss', !left);
        }
        // The picture cards step aside while the manual is searched, and the
        // folded tours open when a match is inside them.
        modal.querySelector('.manual-chapters')?.classList.toggle('is-find-miss', terms.length > 0);
        const topics = modal.querySelector('.manual-task-index');
        if (topics) {
          const hasTopic = Boolean(topics.querySelector('article:not(.is-find-miss)'));
          topics.classList.toggle('is-find-miss', Boolean(terms.length) && !hasTopic);
          if (terms.length && hasTopic) topics.open = true;
        }
        const more = modal.querySelector('.manual-more');
        if (more && terms.length && more.querySelector(`:is(${MANUAL_BLOCKS}):not(.is-find-miss)`)) more.open = true;
        markManual(shown, terms.map(term => term.toLocaleLowerCase()));
        if (count) {
          count.textContent = !terms.length ? ''
            : !shown.length ? uiT('Nothing in the manual mentions that.')
              : shown.length === 1 ? uiT('1 section found')
                : uiT('{count} sections found', { count: shown.length });
        }
        if (!terms.length && manualBeforeSearch) {
          for (const [group, open] of manualBeforeSearch.groups) group.open = open;
          body.scrollTop = manualBeforeSearch.top;
          manualBeforeSearch = null;
        }
        return terms.length ? shown.length : blocks.length;
      }

      function setupManualSearch(modal) {
        const input = modal.querySelector?.('#manual-search');
        if (!input) return;
        listen(input, 'input', () => findInManual(input.value));
        listen(input, 'keydown', event => {
          // Escape clears a search before it closes the manual.
          if (event.key === 'Escape' && input.value) {
            event.preventDefault();
            event.stopPropagation();
            findInManual('');
          } else if (event.key === 'Enter') {
            event.preventDefault();
            modal.querySelector('.manual-body')?.querySelector?.(
              `:is(${MANUAL_BLOCKS}):not(.is-find-miss)`)?.scrollIntoView?.({ block: 'start' });
          }
        });
      }

      function setupManual() {
        const modal = elements.manualModal;
        if (!modal) return;
        setupManualSearch(modal);
        listen(doc, 'click', event => {
          const openControl = event.target.closest('[data-open-manual]');
          if (openControl) {
            event.preventDefault();
            setManualOpen(true);
            return;
          }
          // A chapter's picture card: its chapter, from the top.
          const chapter = event.target.closest('[data-manual-chapter]');
          if (chapter && modal.contains(chapter)) {
            const section = modal.querySelector(`.manual-section img[src="help/${chapter.dataset.manualChapter}.webp"]`)
              ?.closest('.manual-section');
            section?.scrollIntoView?.({ block: 'start' });
            section?.querySelector('h3')?.setAttribute('tabindex', '-1');
            section?.querySelector('h3')?.focus?.({ preventScroll: true });
            return;
          }
          if (event.target.closest('[data-close-manual]')) {
            event.preventDefault();
            setManualOpen(false);
          }
        });
        listen(modal, 'click', event => {
          if (event.target === modal) setManualOpen(false);
        });
        listen(doc, 'keydown', event => {
          if (event.key === 'Escape' && !event.defaultPrevented && !modal.inert
              && !modal.classList.contains('hidden')) {
            setManualOpen(false);
          }
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        setupWorldPanel();
        setupTabs();
        setupManual();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        ++navigationIntent;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init,
        render: switchTab,
        dispose,
        setWorldPanelCollapsed,
        setupWorldPanel,
        setupTabs,
        switchTab,
        openManual: setManualOpen,
        findInManual,
        setupManual,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

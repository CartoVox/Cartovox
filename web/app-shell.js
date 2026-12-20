/* Application shell composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppShell = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { Formatting, InteractionState, actions, elements, services, state } = environment;
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      function composeWorkspaceAssets() {
        return window.AtlasWorkspaceAssets.create({
          document, enhanceMarkup: host => window.atlasLayout?.enhanceMarkup(host),
          tabGroups: {manuscript: 'manuscript', chronicle: 'chronicle',
            explorer: 'create', settings: 'create', studio: 'world',
            atlas: 'world', travel: 'world', campaign: 'world', dossier: 'world',
            scenes: 'embedded', settlement: 'embedded', tabletop: 'embedded', empire: 'embedded',
            history: 'history', 'region-project': 'world', discover: 'discover'},
          // Create's sheet (`brief`) comes before Create and before a world:
          // opening one reads and resets the sheet the next world starts from.
          // App settings and the update card both show release notes. The
          // Chronicle and every World map draw through the same annotation
          // geometry, which loads with either workspace.
          dependencies: {create: ['brief'], world: ['planet', 'art', 'brief', 'map-annotations', 'flythrough', 'animation', 'ring-system'],
            flythrough: ['planet'], title: ['ring-system'],
            render: ['art'], manuscript: ['art'], history: ['animation'],
            settings: ['release-notes'], 'update-card': ['release-notes'], chronicle: ['map-annotations', 'animation']},
        });
      }

      function composeDialogsDomain() {
        return window.AtlasDialogs.create({
          document,
          elements,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
        });
      }

      function composeWorkspaceNavigationDomain() {
        return window.AtlasWorkspaceNavigation.create({
          document,
          state,
          elements,
          storage: localStorage,
          HTMLElement: window.HTMLElement,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          onPlanetResize: () => window.planetGlobe?.onResize(),
          syncLoreOverlay: actions.syncLoreOverlay,
          closeCompactWorldPanelsAfterNavigation: actions.closeCompactWorldPanelsAfterNavigation,
          renderCapabilityTour: actions.renderCapabilityTour,
          syncMapOverlays: actions.syncMapOverlays,
          loadAtlasPlates: actions.loadAtlasPlates,
          relayoutAtlasPlate: actions.relayoutAtlasPlate,
          loadTravelLab: actions.loadTravelLab,
          loadCampaigns: actions.loadCampaigns,
          loadHistoricalMap: actions.loadHistoricalMap,
          loadManuscript: actions.loadManuscript,
          flushManuscript: actions.flushManuscript,
          restoreSettingsDraft: actions.restoreSettingsDraft,
          renderActiveCodexView: actions.renderActiveCodexView,
          loadSettingsSchema: actions.loadSettingsSchema,
          loadArchive: actions.loadArchive,
          loadGallery: () => services.galleryDomain.load(),
          loadWorldIntoStudio: actions.loadWorldIntoStudio,
          loadRegionalProjects: actions.loadRegionalProjects,
          prepareTab: tabId => {
            const pending = services.workspaceAssets.prepareTab(tabId);
            if (!pending) return null;
            const end = InteractionState?.activity?.(document);
            return pending.then(() => clearWorkspaceFailure(tabId), error => {
              error.workspaceTab = tabId;
              throw error;
            }).finally(() => end?.());
          },
          onLoadError: announceWorkspaceFailure,
          onTabShown: tabId => {
            // The World workspace is a choice of the world it holds: the
            // app's quiet reopen of the last one shows from here on.
            if (tabId === 'studio') actions.revealQuietOpen?.();
            services.embeddedPagesDomain.tabShown(tabId);
            services.makeGuidesDomain?.tabShown(tabId);
            if (tabId === 'discover') services.discoverDomain?.show();
            services.generationJobsDomain?.tabShown?.(tabId);
            // Opening a saved world writes its seed into Create's field; on the way
            // back the chosen candidate takes it again.
            if (tabId === 'explorer') actions.syncGenerationAction();
          },
        });
      }

      function composeEmbeddedPagesDomain() {
        const pages = services.workspaceAssets.defer('embedded', () => window.AtlasEmbeddedPages.create({
          document,
          window,
          origin: window.location.origin,
          switchTab,
          activeWorldId: () => state.activeWorldId,
          followWorldLink: params => actions.followSceneLink(params),
          notify: notice => InteractionState?.notify?.(document, notice),
        }), { tabShown() {}, tabFor: () => null, loadedAddress: () => null, flush: () => true }).init();
        // The tabletop launcher can be the first caller, before any frame exists.
        window.CartoVoxHost = Object.freeze({ navigate: href => pages.navigate(href) });
        return pages;
      }

      /* What's new (whats-new.js): loaded the first time it is asked for. */
      let whatsNew = null;
      async function openWhatsNew(position = 0) {
        await services.workspaceAssets.ensure('whats-new');
        whatsNew ||= window.CartoVoxWhatsNew.create({
          document,
          window,
          state: () => state,
          switchTab,
          // The City builder and Scene Studio open in their frames.
          openPage: path => services.embeddedPagesDomain.open(path),
          // The Underworld card opens the Underworld map.
          selectMapView: view => services.mapCatalogDomain.selectMapView(view),
          edition: window.CartoVoxFirstRunTour?.WHATS_NEW_EDITION,
          onOwnWorlds: () => switchTab('archive'),
          markSeen: () => {
            window.CartoVoxFirstRunTour?.markWhatsNewSeen(localStorage);
            const pill = document.querySelector('.title-chip-new');
            if (pill) pill.hidden = true;
          },
          // Its opener has gone (the update card) or is hidden (the manual):
          // the title menu, or the rail's Help, has the keys.
          focusFallback: () => {
            if (services.titleScreenDomain?.isShown?.()) services.titleScreenDomain.focusMenu();
            else document.querySelector('.app-header [data-open-manual]')?.focus({ preventScroll: true });
          },
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
        }).init();
        whatsNew.open(position);
        return whatsNew;
      }

      function composeFirstRunTourDomain() {
        return window.CartoVoxFirstRunTour.create({
          document,
          window,
          storage: localStorage,
          onDemand: true,
          onOwnWorld: async () => {
            await switchTab('explorer');
            actions.openCreateRouteChooser?.();
          },
          /* After an update, the small card; it offers What's new when this
             version has a tour the author has not seen. */
          onUpdated: (previous, version, { tour } = {}) => services.workspaceAssets.ensure('update-card')
            .then(() => window.CartoVoxUpdateCard.open({ document, window, previous, version,
              onTour: tour ? () => openWhatsNew().catch(() => { /* Help still offers it */ }) : null,
              onClose: ({ hadFocus }) => { if (hadFocus) services.titleScreenDomain?.focusMenu?.(); } }))
            .catch(() => { /* Settings has the notes */ }),
          /* The welcome is a card on the title screen: offered with the title
             screen gone, it puts it back; closed, the menu has the keys. */
          showTitle: () => services.titleScreenDomain?.show(),
          onClose: ({ hadFocus } = {}) => { if (hadFocus) services.titleScreenDomain?.focusMenu?.(); },
          /* The welcome offers Tools shown once; it is the preferences record's
             setting, the same one Layout and App settings carry. */
          toolsShown: () => window.atlasAppSettings?.get?.()?.workspace?.surface || 'everything',
          chooseToolsShown: surface => window.atlasAppSettings?.set?.({ workspace: { surface } }),
          focus: () => window.atlasAppSettings?.get?.()?.workspace?.focus || 'everything',
          chooseFocus: focus => window.atlasAppSettings?.set?.({ workspace: { focus } }),
        });
      }

      function composeDesktopIntegrationDomain() {
        return window.AtlasDesktopIntegration.create({
          document,
          window,
          state,
          elements,
          storage: localStorage,
          offerTour: version => services.firstRunTourDomain.offer(version),
          CustomEvent: window.CustomEvent,
          logError: (...args) => console.error(...args),
        });
      }

      function setupWorkspaceNavigation() {
        return services.workspaceNavigationDomain.init();
      }

      function setWorldPanelCollapsed(collapsed, options = {}) {
        return services.workspaceNavigationDomain.setWorldPanelCollapsed(collapsed, options);
      }

      function setupWorldPanel() {
        return services.workspaceNavigationDomain.setupWorldPanel();
      }

      function setupTabs() {
        return services.workspaceNavigationDomain.setupTabs();
      }

      function switchTab(tabId, options = {}) {
        return services.workspaceNavigationDomain.switchTab(tabId, options);
      }

      function setManualOpen(open) {
        return services.workspaceNavigationDomain.openManual(open);
      }

      function setupManual() {
        return services.workspaceNavigationDomain.setupManual();
      }

      function desktopBridge() {
        return services.desktopIntegrationDomain.bridge();
      }

      function setDesktopSupportStatus(message, isError = false) {
        return services.desktopIntegrationDomain.setSupportStatus(message, isError);
      }

      async function callDesktop(method, ...args) {
        return services.desktopIntegrationDomain.call(method, ...args);
      }

      function renderDesktopInfo(info) {
        return services.desktopIntegrationDomain.render(info);
      }

      function setDesktopUpdateSummary(message, isError = false) {
        return services.desktopIntegrationDomain.setUpdateSummary(message, isError);
      }

      async function initializeDesktopIntegration() {
        return services.desktopIntegrationDomain.initialize();
      }

      /* In the installed app a new-window link leaves the window: pywebview
         hands it to the system browser, which has no window credential, so
         every link to the app's own files ("Original", "Poster PDF", "Open
         base PNG") showed {"error": "This API requires the application
         window"} in Safari or Edge. There, such a link is saved from inside
         the window instead, like every other export. A browser keeps its tab. */
      function appFileLink(event) {
        if (!window.pywebview || event.defaultPrevented || event.button > 0
            || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return null;
        const link = event.target?.closest?.('a[href][target="_blank"]');
        if (!link || link.classList.contains('disabled')
            || link.getAttribute('aria-disabled') === 'true') return null;
        let address;
        try { address = new URL(link.getAttribute('href'), window.location.href); }
        catch (_error) { return null; }
        if (address.origin !== window.location.origin || !address.pathname.startsWith('/api/')) return null;
        return address.pathname + address.search;
      }

      function keepAppFileLinksInTheWindow() {
        if (typeof document.addEventListener !== 'function') return;
        document.addEventListener('click', event => {
          const address = appFileLink(event);
          if (!address) return;
          event.preventDefault();
          openAppFile(address, '_blank');
        }, true);
      }

      function setupDesktopIntegration() {
        keepAppFileLinksInTheWindow();
        return services.desktopIntegrationDomain.init();
      }

      /* The newcomer's welcome is for someone with no worlds: once the
         Library has listed them, the welcome is told whether there are any. */
      function tellWelcomeAboutLibrary() {
        const tab = document.getElementById('tab-archive');
        const read = () => {
          const outcome = tab?.dataset.libraryState;
          if (outcome !== 'ready') return outcome === 'error';
          services.firstRunTourDomain.libraryAnswered((state.savedWorlds || []).length > 0);
          return true;
        };
        if (!tab || read()) return;
        const observer = new MutationObserver(() => { if (read()) observer.disconnect(); });
        observer.observe(tab, { attributes: true, attributeFilter: ['data-library-state'] });
      }

      async function offerFirstRunTour() {
        services.firstRunTourDomain.init();
        tellWelcomeAboutLibrary();
        try {
          const response = await fetch('/api/app-info');
          if (!response.ok) return;
          const info = await response.json();
          services.firstRunTourDomain.offer(info.version || 'unknown');
        } catch (_error) {
          /* No version, no tour: showing it every launch would be worse than
             never showing it. */
        }
      }

      function escapeHtml(value) {
        return Formatting.escapeHtml(value);
      }

      function renderProductState(host, config) {
        if (InteractionState?.render) return InteractionState.render(host, config);
        if (host) host.innerHTML = `<div class="empty-state"><p>${escapeHtml(
          config?.detail || config?.title || '')}</p></div>`;
        return host?.firstElementChild || null;
      }

      async function openAppFile(url, target) {
        const address = String(url || '');
        if (!address.startsWith('/api/')) return window.open(address, target);
        let filename = decodeURIComponent(address.split('?')[0].split('/').pop() || 'download');
        if (filename === 'heightmap'
            && new URLSearchParams(address.split('?')[1] || '').get('format') === 'rebuild') {
          filename = 'rebuild map';
        }
        if (filename === 'layers' && address.includes('/export/layers?')) filename = t('Layer ZIP');
        // Held until the file is saved: the shared notice would leave after 7 s,
        // long before a large export is ready.
        const working = InteractionState?.notify?.(document, {
          kind: 'loading', title: 'Preparing your export…',
          detail: 'A large world can take a minute. It saves as soon as it is ready; you can keep working.',
        }, { duration: 0 });
        try {
          const response = await fetch(address, { credentials: 'same-origin' });
          if (!response.ok) {
            let reason = '';
            try {
              const body = await response.json();
              reason = globalThis.AtlasInterfaceLanguage?.say(body?.i18n?.error, body?.error) || body?.error || '';
            } catch (_error) { reason = ''; }
            throw new Error(reason || t('The server answered {status}.', { status: response.status }));
          }
          if (/\/export\/project_backup(?:\?|$)/.test(address)
              && response.headers?.get?.('Content-Type')?.includes('application/json')) {
            let reason = '';
            try { reason = (await response.json())?.error || ''; } catch (_) { /* damaged error body */ }
            throw new Error(reason || t('The server returned a message instead of a project backup.'));
          }
          const disposition = response.headers?.get?.('Content-Disposition') || '';
          const extended = /(?:^|;)\s*filename\*=UTF-8''([^;]+)/i.exec(disposition);
          const named = /(?:^|;)\s*filename="([^"]+)"|(?:^|;)\s*filename=([^;]+)/i.exec(disposition);
          if (named) filename = (named[1] || named[2]).trim();
          if (extended) {
            try { filename = decodeURIComponent(extended[1].trim()); }
            catch (_) { /* retain the legacy filename if the extended value is damaged */ }
          }
          const blob = await response.blob();
          // A name the server did not give ends in what the file is: the
          // address's last part ("heightmap") is no file name on its own.
          filename = window.AtlasHelpers.downloadName(filename, blob.type);
          const href = URL.createObjectURL(blob);
          const link = document.createElement('a');
          link.href = href;
          link.download = filename;
          link.rel = 'noopener';
          link.hidden = true;
          document.body.appendChild(link);
          link.click();
          link.remove();
          // Revoked later: the save may still be reading it after click returns.
          setTimeout(() => URL.revokeObjectURL(href), 60000);
          working?.remove?.();
          // The installed app says where the file went once it is saved, in
          // the folder the author chose (desktop/downloads.py); this would
          // claim Downloads before the save dialog had been answered.
          if (!window.pywebview?.api) {
            announceInteraction('completed', t('Saved {name}', { name: filename }),
              'It is in your Downloads folder, or wherever your system saves downloads.');
          }
          return true;
        } catch (error) {
          working?.remove?.();
          const notice = announceInteraction('failed', t('Could not export {name}', { name: filename }),
            error?.message || String(error), 'Try again; if it keeps failing, report it from Help.');
          if (notice?.firstElementChild && address.includes('/export/')) {
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.className = 'btn btn-ghost btn-sm';
            retry.textContent = t('Retry');
            retry.addEventListener('click', () => {
              notice.remove();
              openAppFile(address, target);
            }, {once:true});
            notice.firstElementChild.append(retry);
          }
          return false;
        }
      }

      function announceInteraction(kind, title, detail = '', recovery = '') {
        return InteractionState?.notify?.(document, { kind, title, detail, recovery });
      }

      /* One message for a workspace that did not open, said once (the
         loader's own sentence may already say to open it again), and taken
         away when that workspace opens after all. */
      let workspaceFailure = null;
      function announceWorkspaceFailure(error, tabId = error?.workspaceTab) {
        workspaceFailure?.row?.remove();
        const retry = 'Open it again to retry.';
        const detail = String(error?.message || '');
        const repeats = detail.endsWith(retry) || detail.endsWith(t(retry));
        const row = announceInteraction('failed', 'Workspace could not open', detail, repeats ? '' : retry);
        workspaceFailure = row ? { row, tabId } : null;
      }

      function clearWorkspaceFailure(tabId) {
        if (!workspaceFailure || (workspaceFailure.tabId && tabId && workspaceFailure.tabId !== tabId)) return;
        workspaceFailure.row.remove();
        workspaceFailure = null;
      }

      function trackWork(task, options = {}) {
        return window.AtlasHelpers.trackWork(task, options);
      }

      /* A chapter the rebuild review's Mentions to check names ("book/chapter"),
         opened in the Write workspace. */
      async function openBookChapter(reference) {
        const [book, chapter] = String(reference || '').split('/');
        const worldId = state.activeWorldId;
        await services.workspaceAssets.ensure('manuscript');
        const manuscript = services.manuscriptDomain;
        if (state.activeWorldId !== worldId || !await manuscript.flush()) return false;
        if (!await manuscript.load({ force: true }) || state.activeWorldId !== worldId) return false;
        if (!await manuscript.openChapter(book, chapter) || state.activeWorldId !== worldId) {
          announceInteraction('failed', 'The chapter did not open',
            'It may have been renamed or removed since the rebuild.');
          return false;
        }
        await switchTab('manuscript');
        return true;
      }

      function setupDelegatedActions() {
        const activate = async (event) => {
          const control = event.target?.closest?.('[data-ui-action]');
          if (!control || control.disabled) return;
          const action = control.dataset.uiAction;
          if (control.tagName === 'A' || control.dataset.preventDefault === 'true') {
            event.preventDefault();
          }
          switch (action) {
            case 'close-comparison':
              services.candidateChoiceDomain.closeCompare();
              break;
            case 'candidate-inspect':
              actions.selectAndInspectWorld(control.dataset.seed);
              break;
            case 'candidate-generate':
              actions.triggerFullGeneration(control.dataset.seed, control.dataset.preset);
              break;
            case 'candidate-compare':
              actions.toggleCompare(control.dataset.seed);
              break;
            case 'clear-comparison':
              actions.clearCandidateComparison();
              break;
            case 'candidate-curate':
              actions.curateCandidate(control.dataset.seed, control.dataset.curationAction);
              break;
            case 'reset-candidate-filter': {
              actions.resetCandidateFilter();
              break;
            }
            case 'retry-lands':
              actions.retryLandGazetteer();
              break;
            case 'create-checkpoint':
              actions.createCheckpoint();
              break;
            case 'create-publication-atlas':
              switchTab('atlas');
              actions.loadAtlasPlates();
              break;
            case 'use-best-quality-maps':
              actions.toggleBestQualityMaps();
              break;
            case 'upgrade-simulation-resolution':
              actions.upgradeSimulationResolution();
              break;
            case 'update-world-version':
              // The overview follows its world in the build window; the Library
              // updates in its own strip without leaving the shelf.
              if (control.dataset.worldId) services.libraryDomain.updateWorldVersion(control.dataset.worldId);
              else services.worldDashboardDomain.updateVersion();
              break;
            case 'put-back-world-version':
              services.worldDashboardDomain.putBackVersion();
              break;
            case 'rebuild-world':
              services.libraryDomain.rebuildWorld(control.dataset.worldId);
              break;
            case 'update-all-worlds':
              services.libraryDomain.updateAllWorlds();
              break;
            case 'stop-world-updates':
              services.libraryDomain.stopWorldUpdates();
              break;
            case 'refresh-atlas-labels':
              actions.refreshAtlasLabels();
              break;
            case 'reuse-world-recipe':
              actions.reuseWorldRecipe();
              break;
            case 'edit-world-setup': {
              const id = control.dataset.worldId || state.activeWorldId;
              try {
                await services.workspaceAssets.ensure('create');
                await window.AtlasWorldSetup.open(id);
              } catch (error) {
                announceInteraction('failed', t('Edit world setup'), error.message);
              }
              break;
            }
            case 'replicate-world':
              services.worldRecipeDomain.replicateWorld(state.activeWorldId, { control });
              break;
            case 'reseed-world':
              services.worldDashboardDomain.reseedWorld();
              break;
            case 'export-world-recipe':
              services.worldRecipeDomain.exportWorld(state.activeWorldId, { control });
              break;
            case 'restore-revision':
              actions.restoreRevision(control.dataset.revisionId);
              break;
            case 'age-world-deep-time':
              switchTab('history');
              services.geologicHistoryDomain.ageWorld(state.activeWorldId)?.catch?.(error =>
                announceInteraction?.('unavailable', error.message));
              break;
            case 'open-geologic-history':
              switchTab('history');
              services.geologicHistoryDomain.open(control.dataset.historyId).catch(error =>
                announceInteraction?.('unavailable', error.message));
              break;
            case 'health-focus':
              actions.focusHealthFinding(
                Number(control.dataset.latitude), Number(control.dataset.longitude),
                control.dataset.layer || 'relief', control.dataset.checkId || '');
              break;
            case 'basin-repair-open':
              actions.openBasinRepair(control.dataset.checkId);
              break;
            case 'basin-repair-preview': {
              const value = control.closest('[data-health-repair-card]')?.querySelector('select')?.value;
              if (value) actions.previewBasinRepair(Number(value));
              break;
            }
            case 'basin-repair-undo':
              actions.undoBasinRepair(control.dataset.revision);
              break;
            case 'health-repair-compare':
              window.AtlasRebuildDrafts?.startRepair(control.dataset.checkId, control);
              break;
            case 'health-repair':
              actions.prepareHealthRepair(encodeURIComponent(control.dataset.checkId || ''));
              break;
            case 'health-repair-apply':
              actions.applyHealthRepair(encodeURIComponent(control.dataset.checkId || ''));
              break;
            case 'health-repair-discard':
              actions.discardHealthRepair();
              break;
            case 'health-repair-show':
              actions.showHealthRepairReach();
              break;
            case 'plausibility-focus':
              actions.focusPlausibilityFinding(control.dataset.checkId || '');
              break;
            case 'plausibility-explain':
              actions.explainPlausibilityFinding(control.dataset.checkId || '');
              break;
            case 'open-codex-view':
              actions.openCodexView(control.dataset.view);
              break;
            case 'open-land-region':
              actions.showLandRegionPage(control.dataset.landRegion);
              break;
            case 'open-market-route-editor':
              await window.AtlasCommand?.instance?.run('act:draw-road');
              break;
            case 'land-show-map': {
              const latitude = Number(control.dataset.latitude);
              const longitude = Number(control.dataset.longitude);
              if (Number.isFinite(latitude) && Number.isFinite(longitude)) {
                document.getElementById?.('btn-close-region')?.click();
                actions.focusWorldMapCoordinate(
                  latitude, longitude, 'natural_regions', false,
                  { label: control.dataset.regionName, glyph: '◆' });
              }
              break;
            }
            case 'land-open-lens': {
              const latitude = Number(control.dataset.latitude);
              const longitude = Number(control.dataset.longitude);
              if (Number.isFinite(latitude) && Number.isFinite(longitude)) {
                const worldId = state.activeWorldId;
                await actions.switchTab('studio');
                if (state.activeWorldId !== worldId || !document.getElementById?.('tab-studio')?.classList.contains('active')) break;
                window.AtlasContinentMaps?.instance?.close?.();
                actions.loadRegionAt(latitude, longitude);
              }
              break;
            }
            case 'lock-name':
              actions.lockName(
                control.dataset.entityId,
                control.hasAttribute('data-name-suggestion')
                  ? control.dataset.nameSuggestion : undefined);
              break;
            case 'preview-name':
              services.codexContentDomain.previewName(control.dataset.entityId, control.dataset.nameSuggestion);
              break;
            case 'name-meaning':
              services.codexContentDomain.editNameMeaning(control.dataset.entityId);
              break;
            case 'name-since':
              services.codexContentDomain.dateName(control.dataset.entityId);
              break;
            case 'name-by-meaning':
              services.nameByMeaningDomain.show(control.dataset.entityId, {
                preview: (id, name, meaning) => services.codexContentDomain.previewName(id, name, {meaning}),
              });
              break;
            case 'apply-name-batch':
              actions.applySuggestedNameBatch();
              break;
            case 'restore-name':
              services.codexContentDomain.restoreReleasedName(
                control.dataset.nameSuggestion, control.dataset.entityId);
              break;
            case 'restore-entry':
              services.codexContentDomain.restoreReleasedEntry(control.dataset.entityId);
              break;
            case 'open-book-chapter':
              openBookChapter(control.dataset.entityId)
                .catch(error => console.error('Opening the chapter failed:', error));
              break;
            case 'open-world':
              actions.loadWorldIntoStudio(control.dataset.worldId, { control, fresh: true });
              break;
            case 'open-submap':
              try {
                sessionStorage.setItem('cartovox.pendingSubmap', JSON.stringify({
                  worldId: control.dataset.worldId,
                  kind: control.dataset.submapKind,
                  number: control.dataset.submapKind === 'continent' ? Number(control.dataset.submapId) : null,
                  region: control.dataset.submapKind === 'region' ? control.dataset.submapId : null,
                  level: control.dataset.submapLevel || 'standard',
                  view: 'relief',
                  projection: 'laea',
                  fx: 0.5,
                  fy: 0.5,
                  zoom: 1,
                }));
              } catch (_error) { /* a private window opens the world map */ }
              actions.loadWorldIntoStudio(control.dataset.worldId, { control, fresh: true });
              break;
            case 'favorite-world':
              actions.toggleFavorite(
                control.dataset.worldId, control.dataset.favorite === 'true');
              break;
            case 'delete-world':
              actions.deleteArchivedWorld(control.dataset.worldId);
              break;
            case 'rename-world':
              actions.renameWorld(control.dataset.worldId);
              break;
            case 'show-world-folder':
              services.libraryDomain.showWorldFolder(control.dataset.worldId);
              break;
            case 'duplicate-world':
              services.libraryDomain.duplicateWorld(control.dataset.worldId);
              break;
            // The same complete project backup as the world's Export menu,
            // from its card: the Library had Rename and Delete but no way to
            // keep a copy without opening the world first.
            case 'backup-world':
              openAppFile(`/api/worlds/${encodeURIComponent(control.dataset.worldId)}`
                + '/export/project_backup?include_cache=1', '_self')
                .catch(error => console.error('The backup failed:', error));
              break;
            case 'archive-world':
              services.libraryDomain.setArchived(
                control.dataset.worldId, control.dataset.archived === 'true');
              break;
            // A Library card's "Build another like this": every input the
            // world was built from but its seed, on the Create sheet, so
            // the next search finds its siblings.
            case 'replicate-library-world':
              services.worldRecipeDomain.replicateWorld(control.dataset.worldId, {
                control, includeSeed: false, currentTerrain: false, label: control.dataset.worldName,
                eyebrow: 'Build another like this',
              });
              break;
            default:
              break;
          }
        };
        document.addEventListener('click', activate);
        document.addEventListener('keydown', event => {
          if (!['Enter', ' '].includes(event.key)) return;
          const control = event.target?.closest?.('[data-ui-action]');
          if (!control || ['BUTTON', 'A'].includes(control.tagName)) return;
          event.preventDefault();
          control.click();
        });
      }

      function requestConfirmation(options) {
        return services.dialogsDomain.confirm(options);
      }

      function requestTextInput(options) {
        return services.dialogsDomain.text(options);
      }

      return {
        composeWorkspaceAssets,
        composeDialogsDomain,
        composeWorkspaceNavigationDomain,
        composeEmbeddedPagesDomain,
        composeFirstRunTourDomain,
        composeDesktopIntegrationDomain,
        openWhatsNew,
        setupWorkspaceNavigation,
        setWorldPanelCollapsed,
        setupWorldPanel,
        setupTabs,
        switchTab,
        setManualOpen,
        setupManual,
        desktopBridge,
        setDesktopSupportStatus,
        callDesktop,
        renderDesktopInfo,
        setDesktopUpdateSummary,
        initializeDesktopIntegration,
        setupDesktopIntegration,
        offerFirstRunTour,
        escapeHtml,
        renderProductState,
        openAppFile,
        announceInteraction,
        announceWorkspaceFailure,
        clearWorkspaceFailure,
        trackWork,
        setupDelegatedActions,
        requestConfirmation,
        requestTextInput,
      };
    }
    return { create };
}));

/* Application library composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppLibrary = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    // The Library shell's words in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // The Full tier's grid (world/generation_quality.py): a world this fine
    // or finer is a large one to open.
    const LARGE_WORLD_CELLS = 1440 * 720;
    function create(environment) {
      const { Formatting, actions, elements, services, state } = environment;

      function composeLibraryDomain() {
        return window.AtlasLibrary.create({
          document,
          state,
          elements: {
            archiveGrid: elements.archiveGrid,
            archiveCount: elements.archiveCount,
          },
          fetch: (...args) => window.fetch(...args),
          requestConfirmation: actions.requestConfirmation,
          requestTextInput: actions.requestTextInput,
          // The open world renames through the Lore editor, which holds its canon.
          renameActiveWorld: name => services.loreEditorDomain.renameWorld(name),
          announce: actions.announceInteraction,
          openWorld: worldId => loadWorldIntoStudio(worldId, { fresh: true }),
          figure: actions.figure,
          goCreate: async () => {
            actions.switchTab('explorer');
            await actions.answerCreateRoute('generate', window.AtlasCreateWorkspaceController?.knownPurpose() || 'writing', { silent: true });
            services.createGenerationControlsDomain.setSeedShortcut(true);
            window.AtlasCreateWorkspaceController?.go('build');
          },
          flushDocuments: () => services.renderStudioDomain.flush(),
          flushManuscript: actions.flushManuscript,
          value: actions.num,
          displayUnit: actions.displayUnit,
          logError: (...args) => console.error(...args),
          clearActiveWorld: () => {
            state.activeWorldId = null;
            state.activeWorldData = null;
            localStorage.removeItem('fantasymap.activeWorldId');
            window.mapEditor?.activateWorld(null);
            actions.setWorldUIState('empty');
            actions.resetTravelLab();
            actions.clearMapCatalog('No world open');
            actions.renderActiveCodexView();
          },
        });
      }

      function composeGalleryDomain() {
        return window.AtlasGallery.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          openWorld: (worldId, options) => loadWorldIntoStudio(worldId, { fresh: true, ...options }),
          switchTab: actions.switchTab,
          formatDate: seconds => Formatting.dateStamp(seconds),
          logError: (...args) => console.error(...args),
        });
      }

      function composeExampleWorldDomain() {
        return window.CartoVoxExampleWorld.create({
          document,
          fetch: (...args) => window.fetch(...args),
          openWorld: (worldId, options) => loadWorldIntoStudio(worldId, { fresh: true, ...options }),
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
          reviewUnusable: () => {
            actions.switchTab('archive');
            loadArchive();
          },
          setTimeout: (...args) => window.setTimeout(...args),
          clearTimeout: (...args) => window.clearTimeout(...args),
        });
      }

      function composeStorageManagerDomain() {
        return window.AtlasStorageManager.create({
          document,
          request: (url, options) => fetch(url, options),
          formatting: Formatting,
          requestConfirmation: actions.requestConfirmation,
          logError: (...args) => console.error(...args),
        });
      }

      function renderQuickstartCard() {
        return services.libraryDomain.renderQuickstartCard();
      }

      async function loadArchive() {
        return services.libraryDomain.loadArchive();
      }

      function trashElements() {
        return services.libraryDomain.trashElements();
      }

      function formatBytes(bytes) {
        return services.libraryDomain.formatBytes(bytes);
      }

      function formatExpiry(entry) {
        return services.libraryDomain.formatExpiry(entry);
      }

      function renderTrash(data) {
        return services.libraryDomain.renderTrash(data);
      }

      async function loadTrash() {
        return services.libraryDomain.loadTrash();
      }

      async function trashCommand(action, body = {}) {
        return services.libraryDomain.trashCommand(action, body);
      }

      function setupTrash() {
        return services.libraryDomain.init();
      }

      function renderArchiveGrid(worlds) {
        return services.libraryDomain.renderArchiveGrid(worlds);
      }

      /* One open of a world at a time. The app reopens the last world as it
         starts, with no button and so a held "Still opening" notice of its
         own; an author who clicks Resume meanwhile asked for the same world,
         and a second open drew a second, identical notice and filled every
         panel twice. A request for the world already opening joins that
         open instead: its button says Opening, no second notice is drawn,
         and if it asked for the world view it gets it as soon as the open
         shows the map. Waiting for the whole open (every panel's read) left
         Resume on the Library behind a spinner for over 5 s while the app's
         own reopen filled panels nobody could see yet (re-audit 2). A region
         world shows its map only once its region is open, so it still waits
         for the home map to be chosen.

         That reopen is quiet (options.quiet, app-startup.js): an author
         who went straight to Create, Write or the title screen saw "Still
         opening" and the bar flash for a world they had not asked for.
         It shows nothing until the author chooses that world -- by an
         open of its id or by going to the World workspace -- and then
         shows as any open would. One that finished meanwhile opens at
         once; one that failed says so only then. */
      let pendingOpen = null;
      let cancelOpeningPicture = null;
      // A quiet reopen that finished out of sight, or failed out of sight.
      let quietReady = null;
      let quietFailure = null;

      /* The World workspace is showing: the author chose the world it
         holds. A quiet open shows from now on, a quiet failure is said, and
         a later open of that world reads it again as any open does (the
         map may have been moved since). */
      function revealQuietOpen() {
        quietReady = null;
        state.quietWorldId = null;
        if (pendingOpen?.quiet) pendingOpen.quiet.reveal();
        const failure = quietFailure;
        quietFailure = null;
        // A different world is open now: that failure is old news.
        if (!failure || (state.activeWorldId && state.activeWorldId !== failure.worldId)) return false;
        failure.say();
        return true;
      }

      function abortPendingOpen() {
        quietReady = null;
        if (pendingOpen) {
          pendingOpen.controller.abort(new DOMException('World open superseded', 'AbortError'));
          pendingOpen = null;
          state.openingWorldId = null;
        }
      }

      function loadWorldIntoStudio(worldId, options = {}) {
        if (pendingOpen && pendingOpen.worldId === worldId && !options.supersede) {
          const joined = pendingOpen;
          joined.quiet?.reveal();
          state.quietWorldId = null;
          const navigation = state.primaryNavigationRevision || 0;
          const control = options.control || null;
          return actions.trackWork(Promise.race([joined.mapReady, joined.promise]).then(() => {
            if (!joined.controller.signal.aborted && options.restoreTab !== false
                && state.activeWorldId === worldId
                && (state.primaryNavigationRevision || 0) === navigation) {
              actions.switchTab('studio');
            }
          }), {
            control,
            working: control?.textContent?.trim() ? 'Opening…' : undefined,
            notice: false,
          });
        }
        // The quiet reopen already opened it fresh, out of sight: an author
        // open of it now only shows it. A reload (no fresh) reads it again.
        const ready = quietReady;
        quietReady = null;
        // Any open asked for now is the author's: the world chip names it.
        if (!options.quiet) state.quietWorldId = null;
        if (ready && ready.worldId === worldId && options.fresh === true && !options.quiet
            && !options.supersede && state.activeWorldId === worldId) {
          quietFailure = null;
          return options.restoreTab === false ? Promise.resolve() : Promise.resolve(actions.switchTab('studio'));
        }
        if (!options.quiet) {
          // The open asked for now says what happens to it; an earlier
          // quiet failure (this world's or another's) is not news any more.
          quietFailure = null;
        }
        let mapReached = () => {};
        if (pendingOpen) {
          pendingOpen.controller.abort(new DOMException('World open superseded', 'AbortError'));
        }
        const controller = new AbortController();
        const open = {
          worldId,
          controller,
          promise: null,
          mapReady: new Promise(resolve => { mapReached = resolve; }),
          // Its notice, bar and failure wait for the author to choose it;
          // with the World workspace already showing, it was chosen.
          quiet: null,
        };
        if (options.quiet && !document.getElementById('tab-studio')?.classList.contains('active')) {
          open.quiet = globalThis.AtlasInteractionState?.quietWork?.({
            signal: controller.signal,
            paths: [`/api/worlds/${encodeURIComponent(worldId)}`],
          }) || null;
          // Nothing names it either: the world chip stays empty until the
          // author chooses this world (owner, 1.0.1).
          if (open.quiet) state.quietWorldId = worldId;
        }
        // The world chip names the world while it opens (atlas-command.js).
        state.openingWorldId = worldId;
        open.promise = openWorldNow(worldId, options, mapReached, open.controller.signal, open.quiet).then(failure => {
          // Still out of sight when it settled: nothing is said now.
          if (open.quiet?.quiet && !open.controller.signal.aborted) {
            if (failure) quietFailure = { worldId, ...failure };
            else quietReady = { worldId };
          }
          // Startup restores the pending Create draft after the open settles.
          // If a card took over, let its schema reset finish first.
          if (open.controller.signal.aborted && pendingOpen !== open) return pendingOpen?.promise;
        }).finally(() => {
          open.quiet?.end();
          if (pendingOpen === open) {
            pendingOpen = null;
            state.openingWorldId = null;
          }
        });
        pendingOpen = open;
        return open.promise;
      }

      /* Resolves once the open world's map picture is decoded, or after
         ``limit`` ms (a region world opens on its region; a picture can
         fail). */
      function mapPictureShown(worldId, limit, signal) {
        const image = document.getElementById('active-map-img');
        const source = image?.getAttribute('src') || '';
        if (signal.aborted || !image || !source.includes(`/worlds/${encodeURIComponent(worldId)}/`)
            || (image.complete && image.naturalWidth > 0)) return Promise.resolve();
        return new Promise(resolve => {
          const heard = new AbortController();
          const done = () => { heard.abort(); clearTimeout(timer); resolve(); };
          const timer = setTimeout(done, limit);
          image.addEventListener('load', done, { signal: heard.signal });
          image.addEventListener('error', done, { signal: heard.signal });
          signal.addEventListener('abort', done, { signal: heard.signal });
        });
      }

      /* The whole world record once its head has opened the map
         (GET /api/worlds/{id}; the head is ?part=head, world/manager.py
         get_world): the open world's data becomes it, and everything after
         the picture reads it. A flat world's record comes whole. */
      async function wholeRecord(head, signal) {
        if (head.record_part !== 'head') return head;
        const res = await fetch(`/api/worlds/${encodeURIComponent(head.id)}`, { signal });
        const world = await res.json();
        if (!res.ok) throw new Error(world.error || t('Could not open that world'));
        if (!signal.aborted && state.activeWorldData === head) state.activeWorldData = world;
        return world;
      }

      let stopWatching;
      function watchPublication(head, signal) {
        stopWatching?.();
        if (!head.publication) return;
        const strip = document.getElementById('publication-strip');
        const text = strip.querySelector('span');
        const button = strip.querySelector('button');
        const url = `/api/worlds/${encodeURIComponent(head.id)}/publication`;
        let timer;
        let serial = 0;
        const current = () => !signal.aborted && state.activeWorldId === head.id && stopWatching === stop;

        function stop() {
          clearTimeout(timer);
          signal.removeEventListener('abort', stop);
          if (stopWatching !== stop) return;
          stopWatching = null;
          button.onclick = null;
          strip.hidden = true;
        }
        function show(progress) {
          const paused = ['paused', 'failed'].includes(progress.state);
          const names = { goods: t('Goods'), arms: t('Realm arms'), cities: t('City plans'),
            vault: t('Compendium'), books: t('Realm handbooks'), checks: t('Checks') };
          const products = progress.pending?.map(key => names[key]).filter(Boolean) || [];
          text.textContent = progress.state === 'failed'
            ? t('The map is saved. Resume to retry writing the remaining files.')
            : paused ? t('The map is saved. Writing is paused.')
              : t('Still writing {products}', { products: products.slice(0, 3).join(', ') || names.checks });
          button.textContent = paused ? t('Resume') : t('Pause');
          button.dataset.tip = paused ? t('Finish writing the files for this world.')
            : t('Pause after the current files. Opening a tool that needs them resumes writing.');
          button.disabled = progress.state === 'stopping';
          button.onclick = () => update(paused ? 'resume' : 'pause');
          strip.hidden = false;
          timer = setTimeout(update, paused ? 3000 : 750);
        }
        async function update(action) {
          clearTimeout(timer);
          if (!current()) return stop();
          const ticket = ++serial;
          if (action) button.disabled = true;
          try {
            const res = await fetch(url, { signal, cache: 'no-store', ...(action && {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }),
            }) });
            if (!res.ok) throw new Error(res.statusText);
            const progress = await res.json();
            if (!current() || ticket !== serial) return;
            if (progress.state !== 'complete') return show(progress);
            // The first picture's record could still be missing the freshly
            // calculated goods, arms and city plans. Don't reload the map.
            await state.worldMapShown;
            if (!current()) return;
            const full = await wholeRecord(head, signal);
            if (!current()) return;
            stop();
            state.activeWorldData = full;
            actions.renderWorldDashboard(full);
          } catch {
            if (current() && ticket === serial) show({ state: 'failed' });
          }
        }
        stopWatching = stop;
        signal.addEventListener('abort', stop, { once: true });
        show(head.publication);
      }

      function showOpeningPicture(world, signal) {
        const preview = document.getElementById('home-map-preview');
        const image = preview?.querySelector('img');
        if (!image) return;
        const home = world.region_world;
        const region = Boolean(home?.region);
        const picture = region ? home.picture : world.opening_picture;
        if (!region && picture && preview.dataset.worldId === world.id
            && image.getAttribute('src') === picture) return;
        cancelOpeningPicture?.();
        preview.hidden = !region;
        preview.dataset.worldId = region || picture ? world.id : '';
        image.hidden = !picture;
        if (!picture) {
          image.removeAttribute('src');
          return;
        }
        if (region) {
          image.src = picture;
          return;
        }
        // A cheap saved thumbnail can paint while the selected projection
        // and its full-size picture are drawn. Only that world's decoded
        // map (or an abandoned open) removes the thumbnail.
        const heard = new AbortController();
        const cancel = () => {
          heard.abort();
          signal.removeEventListener('abort', cancel);
          preview.hidden = true;
          preview.dataset.worldId = '';
          image.hidden = true;
          image.removeAttribute('src');
          if (cancelOpeningPicture === cancel) cancelOpeningPicture = null;
        };
        cancelOpeningPicture = cancel;
        signal.addEventListener('abort', cancel, { once: true });
        image.addEventListener('load', () => { preview.hidden = false; },
          { once: true, signal: heard.signal });
        const map = document.getElementById('active-map-img');
        map?.addEventListener('load', () => {
          const source = map.getAttribute('src') || '';
          if (map.naturalWidth > 0 && source.includes(`/worlds/${encodeURIComponent(world.id)}/`)) cancel();
        }, { signal: heard.signal });
        document.addEventListener('cartovox:map-native-tiles-drawn', event => {
          if (state.activeWorldId === world.id && state.activeLayer === event.detail.view
              && map?.classList.contains('is-covered-fit-preview')) cancel();
        }, { signal: heard.signal });
        image.fetchPriority = 'high';
        image.src = picture;
      }

      /* Resolves with nothing, or -- for a quiet open that failed while
         still out of sight -- with { opened, say } for revealQuietOpen. */
      async function openWorldNow(worldId, options, mapReached, signal, quiet = null) {
        // Opening a world is the detail request plus every panel that follows it,
        // and a big world's panels take a while: the Open button that started it
        // says so until the whole of it lands. A thumbnail button has no text,
        // so it shows the spinner alone. The dashboard has its own readiness
        // boundary for the complete saved world record.
        const control = options.control || null;
        const openingNavigationRevision = state.primaryNavigationRevision || 0;
        const listed = state.savedWorlds.find(world => world.id === worldId);
        const name = listed?.name;
        // Only a world of the Full grid or finer is called large while it
        // opens: a Sketch world slow on a cold start was told it was a large
        // world (fresh-eyes walk, Delta V16).
        const grid = listed?.manifest?.resolved_config || {};
        const large = Number(grid.width) * Number(grid.height) >= LARGE_WORLD_CELLS;
        let opened = false;
        // Reads for panels out of sight (the Campaign tab's starters and
        // calendars) wait for this, so the map picture is not queued
        // behind them on the server's one interpreter.
        let mapShown = () => {};
        state.worldMapShown = new Promise(resolve => { mapShown = resolve; });
        // A later open (a Library card pressed while the app reopens the
        // last world) supersedes this one: it stops asking the server for a
        // world nobody is looking at. Its panel reads, ten at a time, held
        // every connection the browser gives the server, so the new world's
        // head and catalogue queued behind them for seconds (re-audit 2).
        return actions.trackWork(async () => {
          let dashboardReady = () => {};
          if (elements.worldDashboard) {
            const dashboard = new Promise(resolve => { dashboardReady = resolve; });
            actions.trackWork(() => dashboard, { region: elements.worldDashboard, notice: false, quiet });
            signal.addEventListener('abort', dashboardReady, { once: true });
          }
          try {
            const freshOpening = options.fresh ?? state.activeWorldId !== worldId;
            const fastOpening = Boolean(listed?.opening_picture && freshOpening);
            const regionFirst = freshOpening && listed?.region_world?.built;
            if (fastOpening) showOpeningPicture(listed, signal);
            // The head of the world's record is asked for while its
            // workspace's scripts load: neither waits on the other, and the
            // first open of a session spent both in turn. The whole record
            // (its summary, lore and checks, 1.7 MB at Quick) was the first
            // picture's longest wait; it is asked for once the picture is
            // shown (wholeRecord).
            // Both go first to the next free connection: the browser gives the
            // server six, and a world still filling its panels can hold them.
            const headPart = fastOpening || regionFirst ? 'head&maps=opening' : 'head';
            const detail = fetch(`/api/worlds/${encodeURIComponent(worldId)}?part=${headPart}`,
              { priority: 'high', signal });
            detail.catch(() => {});
            // A cold globe can read the real opening view first. A kept
            // catalogue or a different saved home comes back in full.
            const catalogueOptions = { cache: 'no-store', priority: 'high', signal };
            let openingCatalog = null;
            if (!regionFirst) {
              openingCatalog = fastOpening
                ? fetch(`/api/worlds/${encodeURIComponent(worldId)}/maps?part=opening`, catalogueOptions)
                : fetch(`/api/worlds/${encodeURIComponent(worldId)}/maps`, catalogueOptions);
              openingCatalog.catch(() => {});
            }
            await services.workspaceAssets.ensure('world');
            if (signal.aborted) return;
            // A range input can still be inside the short draft debounce when the
            // author opens or imports a world. Commit that pending sheet before the
            // saved-world preset is allowed to touch the shared controls.
            actions.flushSettingsDraft();
            const res = await detail;
            let world = await res.json();
            if (signal.aborted) return;
            if (!res.ok) throw new Error(world.error || t('Could not open that world'));
            if (world.ready === false) {
              throw new Error(world.project_status === 'generating'
                ? t('This world is still generating. It can be opened after its first save completes.')
                : t('This world has no completed save and cannot be opened safely.'));
            }
            actions.cancelCandidatePreview({ hide: true });
            const changedWorld = state.activeWorldId !== world.id;
            const changedRing = !changedWorld
              && (state.activeWorldData?.ring_system?.active_ring_id || '') !== (world.ring_system?.active_ring_id || '');
            const changedSheet = changedWorld || changedRing;
            // The same world rebuilt: its landmarks, routes and walls are
            // read again, or the overlay goes on showing the world before it.
            const rebuilt = !changedWorld
              && state.activeWorldData?.active_revision !== world.active_revision;
            // An author opening a world (the Library, Resume, the switcher, the
            // gallery, app start) gets it as it is: its home map, no tool panel,
            // no overlay. A reload of the open world (an adopted rebuild draft)
            // keeps where they were.
            const fresh = options.fresh ?? changedWorld;
            if (fresh) showOpeningPicture(world, signal);
            if (changedSheet) actions.discardWorldMapFocus();
            state.activeWorldId = world.id;
            opened = true;
            actions.setWorldUIState('saved');
            state.activeSeed = world.seed;
            state.activeWorldData = world;
            watchPublication(world, signal);
            services.voxelViewer.syncWorld();
            actions.refreshNationBriefVocabulary(world.id);
            if (changedSheet || fresh) actions.setMapMeasureEnabled(false);
            else actions.refreshMapMeasurementVisibility();
            // The measurement store moves to this world at once; its saved
            // lines are read beside the catalogue and awaited after the
            // picture (the tool starts off on an opened world).
            const measurementsRead = services.mapMeasurementDomain?.reload?.();
            state.previewReturnWorldId = null;
            localStorage.setItem('fantasymap.activeWorldId', world.id);
            // The title screen remembers its shape for the next launch.
            if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
              window.dispatchEvent(new CustomEvent('cartovox:world-opened', { detail: { id: world.id } }));
            }
            window.mapEditor?.activateWorld(world.id);

            elements.headerSeedInput.value = world.seed;
            actions.syncPresetUI(world.preset);
            // `world.brief` remains available through activeWorldData for the saved
            // world's dashboard. It must not replace activeBrief: that object and its
            // localStorage record are the draft for the *next* world in Create.
            // Opening a world is inspection, not an implicit "clone this recipe"
            // action. Loading its resolved config here used to contaminate the next
            // generation (including preview-sized grids and solver budgets).
            // Create's sheet is reset once the map is shown (below): it is
            // another workspace's, and its schema read held the map back.
            elements.activeWorldTitle.textContent = world.name;
            updateActiveWorldBadge(world);
            if (changedSheet) {
              state.loreMapData = null;
              state.climatePlausibility = null;
              state.nationBriefReport = null;
              state.regionCatalog = null;
              state.activeRegion = null;
              state.landGazetteer = null;
              state.landGazetteerLoadingWorldId = null;
              state.activeLandRegionId = null;
              state.landRegionDetails = new Map();
              state.landRegionLoading = new Set();
              state.campaignData = null;
              state.regionalProjectData = null;
              state.regionalRouteDraft = [];
              state.historicalMapData = null;
              state.historicalEraIndex = 0;
              actions.stopChroniclePlayback();
              // Leave the presentation, but keep the saved state. On a page load the
              // world is "switched" from nothing to the open world, and clearing here
              // wiped the very record restorePlayerMode() needs.
              actions.setCampaignPlayerMode(false, { persist: false });
              state.cartographerPacks = null;
              state.activeLoreFeatureId = null;
              elements.regionExplorer?.classList.add('hidden');
              actions.closeLoreFeature();
            }
            if (fresh) {
              // Its home view, or the catalogue's default when it names none --
              // never the layer the last world was left on.
              // Close the previous world's tools before exposing this map.
              // Slower panel reads must leave any tool the author opens alone.
              services.worldPanelDomain.closeAllWorldTools();
              state.loreOverlayEnabled = false;
              actions.renderLoreOverlay();
              services.mapCatalogDomain.forgetView?.(world.id);
              state.activeLayer = null;
            }
            // Reset climate tools before this world's first map can be used.
            // The slower catalogue must not clear a change already in hand.
            const climateRead = services.climateLabDomain?.worldChanged?.(world.id);
            // A flat world (experimental) shows its sheet, km scale and card
            // in place of the planet's (flat-world-map.js); any other world
            // puts the planet's back.
            const flatWorld = Boolean(world.flat_world);
            window.AtlasFlatWorldMap?.instance?.worldOpened(world, { fresh, changedWorld, changedRing });
            let triedRegionHome = false;
            let regionOpened = false;
            const regionMaps = window.AtlasContinentMaps?.instance;
            if (regionFirst && world.region_world?.built && regionMaps) {
              if (options.restoreTab !== false
                  && (state.primaryNavigationRevision || 0) === openingNavigationRevision) {
                await actions.switchTab('studio');
              }
              if (signal.aborted) return;
              triedRegionHome = true;
              const presentation = world.region_opening_presentation;
              state.mapPresentation = presentation || null;
              // The saved local ground needs neither the globe beneath it
              // nor Travel's places. Give its first tile the connection.
              const visible = document.getElementById('tab-studio')?.classList.contains('active');
              regionOpened = await regionMaps.openHome(world, {
                signal, waitForGround: visible, view: presentation?.home_view,
              });
              if (signal.aborted) return;
              if (regionOpened) mapReached();
            }
            // A saved opening picture can greet the author without waiting
            // for the full catalogue.
            const showMapWorkspace = async () => {
              if (!world.region_world && options.restoreTab !== false
                  && (state.primaryNavigationRevision || 0) === openingNavigationRevision) {
                await actions.switchTab('studio');
              }
              // Resume may have joined a background reopen from the Library.
              if (!world.region_world && !signal.aborted) mapReached();
            };
            const showingPreview = fresh && Boolean(world.opening_picture);
            if (showingPreview) await showMapWorkspace();
            if (signal.aborted) return;
            let readOpening = false;
            await actions.loadMapCatalog(openingCatalog, signal, {
              preserveCamera: !(fresh || changedRing),
              onOpening: () => { readOpening = true; },
            });
            if (signal.aborted) return;
            if (!showingPreview) await showMapWorkspace();
            // The map picture first. Asked for beside the panels' reads it
            // waited on them: a Full world's first map took 6-11 s cold.
            if (!regionOpened) await mapPictureShown(world.id, 2500, signal);
            if (signal.aborted) return;
            const fullCatalogue = readOpening
              ? actions.loadMapCatalog(null, signal, { keepCurrentDrawing: true }) : null;
            const whole = wholeRecord(world, signal).finally(mapShown);
            [world] = await Promise.all([
              whole, actions.loadSettingsSchema({ reset: true, signal }), measurementsRead, fullCatalogue, climateRead,
            ]);
            if (signal.aborted) return;
            if (flatWorld) {
              // Its own readers answer the map, the cell inspector, Find
              // places and its exports; the planet's panels have nothing to
              // read on a plane yet. Its dashboard is drawn from the record;
              // a part of it that needs the planet is left out, not the world.
              try {
                actions.renderWorldDashboard(world);
              } catch (error) {
                console.warn('The flat world dashboard is partial:', error);
              }
              dashboardReady();
              if (options.restoreTab !== false
                  && (state.primaryNavigationRevision || 0) === openingNavigationRevision) {
                actions.switchTab('studio');
              }
              // A region world on a flat sheet opens on its region (continent-maps.js).
              if (fresh && world.region_world && !triedRegionHome) regionMaps?.openHome(world);
              return;
            }
            actions.renderStatsStrip(world.stats || world.summary && world.summary.planet || {});
            // The globe wears the world's rings, or none (world/planetary_system.py).
            if (window.planetGlobe) window.planetGlobe.setRings(world.sky_system?.rings || null);
            else window.cartovoxPendingRings = world.sky_system?.rings || null;
            actions.renderWorldDashboard(world);
            dashboardReady();
            // Each panel reads its own route and renders only itself, so they
            // are asked for together: one after another, a world opened in
            // the sum of five server answers rather than the longest of them.
            // Campaigns place their pins on the map lore, so they still follow
            // the exploration read.
            await Promise.all([
              actions.loadTravelLab({ force: true, signal }),
              (async () => {
                await actions.loadWorldExploration({ force: changedWorld || rebuilt, signal });
                if (signal.aborted) return;
                // A rebuilt world places its deposits again from the new rock.
                services.depositsDomain.reset();
                await actions.loadCampaigns({ force: true, signal, mapOnly: true });
              })(),
              actions.loadRegionalProjects({ force: true, signal }),
              // The Chronicle owns its server read when it opens. Reconnect it
              // here only if a restored Write workspace is already showing it.
              document.getElementById('tab-chronicle')?.classList.contains('active')
                ? actions.loadHistoricalMap({ force: true, signal }) : null,
            ]);
            if (signal.aborted) return;
            // Startup restores the last world asynchronously; a Manuscript
            // opened meanwhile saw no world, so refresh it if it is open.
            if (document.getElementById('tab-manuscript')?.classList.contains('active')) {
              await actions.loadManuscript({ force: true });
              if (signal.aborted) return;
            }
            actions.loadSimulationHealth(world);
            // The Compendium and Atlas fetch their own editions on entry.
            // Refresh a restored workspace if it stayed open during the load.
            if (document.getElementById('tab-dossier')?.classList.contains('active')) {
              actions.renderActiveCodexView();
            }
            actions.loadLoreOverrides();
            services.vaultSyncDomain.refresh();
            services.syncSafetyDomain.clear();
            services.notesInboxDomain.clear();
            services.liveVaultDomain.clear();
            if (document.getElementById('tab-atlas')?.classList.contains('active')) {
              actions.loadAtlasPlates();
            }
            if (!fresh) actions.restoreWorldPanelArrangement();

            // A region world opens on its region (continent-maps.js).
            if (fresh && !triedRegionHome) regionMaps?.openHome(world);
            if (options.restoreTab !== false
                && (state.primaryNavigationRevision || 0) === openingNavigationRevision) {
              actions.switchTab('studio');
            }
            actions.renderCapabilityTour();
          } catch (err) {
            // A failure of an open the author has already left says nothing
            // about the world they went to.
            if (signal.aborted) return;
            console.error('Failed to load world into studio:', err);
            // Say so where the author is looking. The world switcher and the
            // command palette close as they call this, so a refusal ("still
            // generating") used to leave the author where they were with no word.
            const label = name || (opened && state.activeWorldData?.name) || worldId;
            const say = () => actions.announceInteraction('failed',
              opened ? `${label} opened, but not all of it loaded` : `Could not open ${label}`,
              err?.message || String(err),
              opened ? 'Open it again from the Library; if it keeps failing, report it from Help.'
                : 'The Library shows its state; nothing was changed.');
            // The quiet reopen keeps it for when the author chooses this world.
            if (quiet?.quiet) return { opened, say };
            say();
          } finally {
            signal.removeEventListener('abort', dashboardReady);
            dashboardReady();
            mapShown();
          }
        }, {
          control,
          quiet,
          working: control?.textContent?.trim() ? t('Opening…') : undefined,
          notice: {
            title: name ? t('Still opening {name}', { name }) : t('Still opening this world'),
            detail: large
              ? t('A large world has many panels to fill. It is opening; nothing else is needed.')
              : t('Its panels are still filling. It is opening; nothing else is needed.'),
          },
        });
      }

      /* A rename moved a world's folder to follow its name (web/world-folder.js
         has already carried this browser's records across). The page goes on
         with the world under its new id, without a reload and without
         reopening it -- reopening would reset the panels and the canon
         editor's undo steps the author is in the middle of. The holders of
         the id switch at once, in the event itself, so the request that made
         the rename reads its answer under the new id; anything that still
         names the old one is sent to the new one by the fetch wrapper, and
         the server answers an old id too. */
      function followMovedWorld(event) {
        const { from, to } = event?.detail || {};
        if (!from || !to || from === to) return null;
        const manuscript = services.manuscriptDomain?.view;
        if (manuscript?.worldId === from) manuscript.worldId = to;
        if (window.mapEditor?.currentWorldId === from) window.mapEditor.currentWorldId = to;
        if (state.previewReturnWorldId === from) state.previewReturnWorldId = to;
        // The lore the editors hold, and the revision their next save names.
        if (state.loreSaved?.world === from) state.loreSaved = { ...state.loreSaved, world: to };
        if (state.nameBatchSource?.world === from) state.nameBatchSource.world = to;
        for (const drafts of [state.nameEditDrafts, state.nameMeaningDrafts]) {
          for (const [key, value] of Object.entries(drafts || {})) {
            const [world, entity] = JSON.parse(key);
            if (world !== from) continue;
            const moved = JSON.stringify([to, entity]);
            if (Object.hasOwn(drafts, moved)) continue;
            drafts[moved] = value;
            delete drafts[key];
          }
        }
        if (state.nameBulkDrafts?.has(from) && !state.nameBulkDrafts.has(to)) {
          const draft = state.nameBulkDrafts.get(from);
          draft.world = to;
          state.nameBulkDrafts.set(to, draft);
          state.nameBulkDrafts.delete(from);
        }
        if (state.activeWorldId === from) {
          state.activeWorldId = to;
          const data = state.activeWorldData;
          if (data) {
            const path = String(data.folder?.path || '');
            state.activeWorldData = {
              ...data, id: to,
              ...(data.folder ? { folder: { name: to,
                path: path.endsWith(from) ? path.slice(0, -from.length) + to : path } } : {}),
            };
          }
        }
        return (async () => {
          try {
            await globalThis.AtlasPersistentUndo?.store?.().renameWorld?.(from, to);
          } catch (_error) {
            // Histories that could not move stay under the old id, not lost.
          }
          await loadArchive();
        })();
      }
      globalThis.document?.addEventListener?.('cartovox:world-moved', event => {
        followMovedWorld(event)?.catch(error => console.error('Following a moved world failed:', error));
      });

      function updateActiveWorldBadge(world) {
        services.voxelViewer.syncWorld(world);
        if (!world || !elements.activeWorldBadge) return;
        // Only an unsaved candidate preview wears the badge; a saved world
        // clears whatever the preview left there.
        elements.activeWorldBadge.hidden = true;
        elements.activeWorldBadge.textContent = '';
      }

      async function toggleFavorite(worldId, isFavorite) {
        return services.libraryDomain.toggleFavorite(worldId, isFavorite);
      }

      async function deleteArchivedWorld(worldId) {
        return services.libraryDomain.deleteArchivedWorld(worldId);
      }

      async function renameWorld(worldId) {
        return services.libraryDomain.renameWorld(worldId);
      }

      return {
        composeLibraryDomain,
        composeGalleryDomain,
        composeExampleWorldDomain,
        composeStorageManagerDomain,
        renderQuickstartCard,
        loadArchive,
        trashElements,
        formatBytes,
        formatExpiry,
        renderTrash,
        loadTrash,
        trashCommand,
        setupTrash,
        renderArchiveGrid,
        loadWorldIntoStudio,
        abortPendingOpen,
        revealQuietOpen,
        updateActiveWorldBadge,
        toggleFavorite,
        deleteArchivedWorld,
        renameWorld,
      };
    }
    return { create };
}));

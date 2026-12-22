/* Application history composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { Formatting, actions, elements, services, state } = environment;

      function composeChronicleDomain() {
        return services.workspaceAssets.defer('chronicle', () => window.AtlasChronicle.create({
          document,
          switchTab: actions.switchTab,
          annotations: window.AtlasMapAnnotations,
          historyChanged: () => {
            if (state.activeCodexView === 'timeline' && document.getElementById('tab-dossier')?.classList.contains('active')) {
              actions.renderActiveCodexView();
            }
          },
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          mapViewUrl: actions.mapViewUrl,
          travelSvgGeometry: coordinates => services.travelDomain.svgGeometry(coordinates),
          requestTextInput: actions.requestTextInput,
          requestConfirmation: actions.requestConfirmation,
          skippedRecordNote: actions.skippedRecordNote,
          openPlace: place => services.gazetteerDomain.show(place.id),
          writeScene: (place, event) => services.manuscriptHandoffDomain.open(
            {gazetteerId: place.id, name: place.name, lat: place.lat, lon: place.lon}, null, event),
          openScene: async scene => {
            const worldId = state.activeWorldId;
            await services.workspaceAssets.ensure('manuscript');
            if (state.activeWorldId !== worldId || !await services.manuscriptDomain.flush()) return false;
            if (!await services.manuscriptDomain.load({force: true}) || state.activeWorldId !== worldId) return false;
            const opened = await services.manuscriptDomain.openChapter(scene.book, scene.chapter);
            if (!opened || state.activeWorldId !== worldId) return false;
            if (!services.manuscriptDomain.selectScene(scene.scene, {reveal: true})) {
              throw new Error(t('This manuscript scene is unavailable. Refresh the event connections to see its current links.'));
            }
            await actions.switchTab('manuscript');
            return true;
          },
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
        }), {stopPlayback: () => {}});
      }

      function composeManuscriptDomain() {
        return services.workspaceAssets.defer('manuscript', () => window.AtlasManuscript.create({
          document,
          window,
          state,
          fetch: (...args) => window.fetch(...args),
          storage: localStorage,
          escapeHtml: actions.escapeHtml,
          requestTextInput: actions.requestTextInput,
          requestConfirmation: actions.requestConfirmation,
          announceInteraction: actions.announceInteraction,
          editorKit: window.AtlasEditorKit || null,
          renderMarkdown: (target, markdown) => services.codexBrowserDomain.renderMarkdown(target, markdown),
          openCodexArticle: title => services.codexBrowserDomain.openArticle(title),
          openGazetteerInCodex: id => services.gazetteerDomain.show(id),
          openExternal: actions.openAppFile,
          print: () => window.print(),
          switchTab: actions.switchTab,
          focusMap: (latitude, longitude) => actions.focusWorldMapCoordinate(latitude, longitude, 'relief', true),
          // Checks' "Show the route": the Travel tool solves the journey between
          // two scenes' settlements. Its places are asked for before the tab opens,
          // so the tab's own catalog load already lists them.
          assumedLines: result => services.travelDomain.assumedLines(result),
          showRoute: route => {
            state.travelInclude = [route?.from, route?.to];
            actions.switchTab('travel');
            return services.travelDomain.showJourney(route);
          },
          openChronicleYear: async (year, branch) => {
            const worldId = state.activeWorldId;
            await services.workspaceAssets.ensure('chronicle');
            if (state.activeWorldId !== worldId) return false;
            const opened = await services.chronicleDomain.openYear(year, branch);
            if (opened && state.activeWorldId === worldId) await actions.switchTab('chronicle');
            return opened;
          },
          authorTags: () => services.authorTagsDomain,
          ensureTags: () => services.workspaceAssets.ensure('tags')
            .then(() => services.authorTagsDomain.load().catch(() => null)),
          openTag: id => services.authorTagsDomain.openTag(id),
          openChronicleEvent: async (id, branch) => {
            const worldId = state.activeWorldId;
            await services.workspaceAssets.ensure('chronicle');
            if (state.activeWorldId !== worldId) return false;
            const opened = await services.chronicleDomain.openEvent(id, branch);
            if (opened && state.activeWorldId === worldId) await actions.switchTab('chronicle');
            return opened;
          },
          copyText: text => navigator.clipboard.writeText(text),
          openContinuityReview: page => services.continuityReviewDomain.open(page),
          FileReader,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
        }), {view: {returnSource: null}, flush: () => Promise.resolve(true), adoptChapters: () => false});
      }

      function composeManuscriptHandoffDomain() {
        return window.AtlasManuscriptHandoff.create({
          document, state, manuscript:services.manuscriptDomain, fetch:(...args) => window.fetch(...args), escapeHtml: actions.escapeHtml,
          captureSource:() => ({worldId:state.activeWorldId,
            tab:document.querySelector('.tab-view.active')?.id.replace(/^tab-/, '') || 'studio',
            journey:document.getElementById('tab-travel')?.classList.contains('active')
              ? services.travelDomain.journeyBookmark() : null,
            layer:state.activeLayer, zoom:state.mapZoom, pan:{...state.mapPan},
            regionId:state.regionalProjectData?.active_id || null,
            childView:services.regionalProjectsDomain.active()?.view || 'relief',
            childScroll:{left:document.getElementById('region-project-map')?.scrollLeft || 0,
                         top:document.getElementById('region-project-map')?.scrollTop || 0}}),
          openManuscript:() => {
            if (document.getElementById('tab-travel')?.classList.contains('active')) {
              services.travelDomain.acceptJourney(state.travelResult);
            }
            actions.switchTab('manuscript');
          },
          returnToSource:async source => {
            try {
              const response = await fetch(`/api/worlds/${encodeURIComponent(source.worldId)}`);
              if (!response.ok) throw new Error(t('The source world is unavailable. The scene reference is kept for review.'));
              if (state.activeWorldId !== source.worldId) await actions.loadWorldIntoStudio(source.worldId, {restoreTab:false});
              if (state.activeWorldId !== source.worldId) throw new Error(t('The source world could not be opened.'));
              if (source.tab === 'chronicle' && source.chronicleEventId) {
                await services.workspaceAssets.ensure('chronicle');
                if (state.activeWorldId !== source.worldId) return false;
                const opened = await services.chronicleDomain.openEvent(source.chronicleEventId, source.chronicleBranch || 'canon');
                if (opened && state.activeWorldId === source.worldId) await actions.switchTab('chronicle');
                return opened;
              }
              if (source.tab === 'travel') {
                // Suppress the automatic example route after a reload.
                if (source.journey && !state.travelResult) {
                  state.travelInclude = [source.journey.from, source.journey.to];
                }
                await actions.switchTab('travel');
                if (state.activeWorldId !== source.worldId || !document.getElementById('tab-travel')?.classList.contains('active')) return false;
                if (source.journey && !await services.travelDomain.resumeJourney(source.journey)) {
                  throw new Error(t('Could not solve that journey'));
                }
                return true;
              }
              if (source.tab === 'region-project') {
                await services.regionalProjectsDomain.load({force:true});
                if (!state.regionalProjectData?.projects.some(row => row.id === source.regionId)) throw new Error(t('The source working map is unavailable. Its reference is kept; no other working map was selected.'));
                await services.regionalProjectsDomain.command({action:'activate',project_id:source.regionId});
                const project = services.regionalProjectsDomain.active();
                if (source.childView && state.regionalProjectData.views.some(row => row.id === source.childView)) project.view = source.childView;
                services.regionalProjectsDomain.render();
              }
              actions.switchTab(['studio','region-project','dossier','lore','gazetteer'].includes(source.tab) ? source.tab : 'studio');
              if (source.layer && state.mapCatalog?.some(row => row.id === source.layer)) actions.selectMapView(source.layer);
              state.mapZoom = Math.max(1, Math.min(16, Number(source.zoom) || 1));
              state.mapPan = {x:Number(source.pan?.x) || 0, y:Number(source.pan?.y) || 0};
              actions.clampPan(); actions.updateMapTransform();
              const child = document.getElementById('region-project-map');
              if (child && source.tab === 'region-project') { child.scrollLeft = source.childScroll?.left || 0; child.scrollTop = source.childScroll?.top || 0; }
              return true;
            } catch(error) { actions.announceInteraction('unavailable', 'Return needs review', error.message); return false; }
          },
        });
      }

      function composeReaderPacketDomain() {
        return window.AtlasReaderPacket.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          host: () => elements.dossierContent,
        });
      }

      function composeNarrativeImpactDomain() {
        return window.AtlasNarrativeImpact.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          host: () => elements.dossierContent,
          openReview: (page, options) => services.continuityReviewDomain.open(page, options),
        });
      }

      /* Review across all chapters: renamed places and outdated embedded
         maps (web/continuity-review.js). The open chapter is saved before
         anything is read or written, and the chapters rewritten are handed
         back to the editor. */
      function composeContinuityReviewDomain() {
        const manuscriptLoaded = () => services.workspaceAssets.isLoaded('manuscript');
        return window.AtlasContinuityReview.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          announceInteraction: actions.announceInteraction,
          beforeWrite: () => (manuscriptLoaded() ? services.manuscriptDomain.flush() : Promise.resolve(true)),
          afterWrite: rows => {
            if (!manuscriptLoaded()) return;
            services.manuscriptDomain.adoptChapters(rows);
            services.manuscriptDomain.load({force: true});
          },
        });
      }

      function composeGeologicHistoryDomain() {
        return window.AtlasGeologicHistory.create({
          document,
          window,
          state,
          elements,
          editor: window.AtlasDeepTimeEditor,
          fetch: (...args) => window.fetch(...args),
          displayUnit: actions.displayUnit,
          requestConfirmation: actions.requestConfirmation,
          fixed: Formatting.fixed,
          triggerFullGeneration: actions.triggerFullGeneration,
          generationInputs: () => actions.generationInputs?.(),
          Image: window.Image,
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
          setTimeout: (...args) => window.setTimeout(...args),
          clearTimeout: timer => window.clearTimeout(timer),
          warn: (...args) => console.warn(...args),
        });
      }

      function historySnapshot() {
        return services.geologicHistoryDomain.snapshot();
      }

      function formatHistoryMetric(value, kind) {
        return services.geologicHistoryDomain.formatMetric(value, kind);
      }

      function formatOrbitMetric(value, digits, suffix = '') {
        return services.geologicHistoryDomain.formatOrbitMetric(value, digits, suffix);
      }

      function stopHistoryPlayback() {
        return services.geologicHistoryDomain.stopPlayback();
      }

      function historyPlaybackStep() {
        return services.geologicHistoryDomain.playbackStep();
      }

      function startHistoryPlayback() {
        return services.geologicHistoryDomain.startPlayback();
      }

      function toggleHistoryPlayback() {
        return services.geologicHistoryDomain.togglePlayback();
      }

      function renderGeologicSnapshot(index) {
        return services.geologicHistoryDomain.render(index);
      }

      function setHistoryStageMode(authoring) {
        return services.geologicHistoryDomain.setStageMode(authoring);
      }

      function showGeologicHistory(history) {
        return services.geologicHistoryDomain.show(history);
      }

      async function restoreLatestGeologicHistory() {
        return services.geologicHistoryDomain.restore();
      }

      function setupGeologicHistory() {
        return services.geologicHistoryDomain.init();
      }

      async function loadHistoricalMap(options = {}) {
        if (services.codexBrowserDomain?.chooseWorld?.('chronicle')) return;
        return services.chronicleDomain.load(options);
      }

      function stopChroniclePlayback() {
        return services.chronicleDomain.stopPlayback();
      }

      function setupChronicle() {
        return services.chronicleDomain.init();
      }

      async function loadManuscript(options = {}) {
        if (services.codexBrowserDomain?.chooseWorld?.('manuscript')) return;
        return services.manuscriptDomain.load(options);
      }

      function flushManuscript() {
        return services.manuscriptDomain.flush();
      }

      function setupManuscript() {
        return services.manuscriptDomain.init();
      }

      return {
        composeChronicleDomain,
        composeManuscriptDomain,
        composeManuscriptHandoffDomain,
        composeReaderPacketDomain,
        composeNarrativeImpactDomain,
        composeContinuityReviewDomain,
        composeGeologicHistoryDomain,
        historySnapshot,
        formatHistoryMetric,
        formatOrbitMetric,
        stopHistoryPlayback,
        historyPlaybackStep,
        startHistoryPlayback,
        toggleHistoryPlayback,
        renderGeologicSnapshot,
        setHistoryStageMode,
        showGeologicHistory,
        restoreLatestGeologicHistory,
        setupGeologicHistory,
        loadHistoricalMap,
        stopChroniclePlayback,
        setupChronicle,
        loadManuscript,
        flushManuscript,
        setupManuscript,
      };
    }
    return { create };
}));

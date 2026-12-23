/* Application compendium-content composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCompendiumContent = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      function composeRelationsGraphDomain() {
        return window.AtlasRelationsGraph.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          host: () => elements.dossierContent,
          openEntry: id => openGazetteerEntry(id),
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeLandsBrowserDomain() {
        return window.AtlasLandsBrowser.create({
          document,
          state,
          elements: {
            dossierContent: elements.dossierContent,
          },
          fetch: (...args) => window.fetch(...args),
          displayUnit: actions.displayUnit,
          displayUnitRange: actions.displayUnitRange,
          renderProductState: actions.renderProductState,
          switchTab: actions.switchTab,
          renameRegion: (regionId, name) => services.loreEditorDomain.rename('regions', regionId, name),
          suggestNames: (entity, onSelect) => {
            const id = services.nameByMeaningDomain.resolve(entity);
            return id && services.nameByMeaningDomain.show(id, {generated: true, onSelect});
          },
        });
      }

      /* Author-made tags (web/author-tags.js): the Tags page, and the tag
         pickers the Gazetteer, Your lore and a scene's panel borrow. The
         script is loaded lazily with its "tags" workspace group. */
      function composeAuthorTagsDomain() {
        return window.AtlasAuthorTags.create({
          document, state,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          escapeHtml: actions.escapeHtml,
          announce: actions.announceInteraction,
          confirm: actions.requestConfirmation,
          openGazetteer: id => openGazetteerEntry(id),
          openView: view => services.codexBrowserDomain.openView(view),
          openScene: async ({ book, chapter, scene, ring_id } = {}) => {
            const worldId = state.activeWorldId;
            await services.workspaceAssets.ensure('manuscript');
            if (state.activeWorldId !== worldId) return false;
            if (!await services.manuscriptDomain.flush()) return false;
            if (ring_id && state.activeWorldData?.ring_system?.active_ring_id !== ring_id) {
              await window.AtlasFlatWorldMap?.instance?.switchRing(ring_id, { worldId, restoreTab: false });
              if (state.activeWorldId !== worldId || state.activeWorldData?.ring_system?.active_ring_id !== ring_id) return false;
            }
            if (!await services.manuscriptDomain.load({ force: true })) return false;
            await actions.switchTab('manuscript');
            if (state.activeWorldId !== worldId) return false;
            if (!await services.manuscriptDomain.openChapter(book, chapter)) return false;
            services.manuscriptDomain.selectScene(scene, { reveal: true });
            return true;
          },
          openTag: id => services.authorTagsDomain.openTag(id),
        });
      }

      /* Species and creatures: the author's bestiary and the world's species,
         listed and searched like the Lands browser. Editing reuses the
         editors that already own them; this composes the bestiary's one
         dialog and hands the species to the shared wildlife editor. */
      function composeSpeciesBrowserDomain() {
        return window.AtlasSpeciesBrowser.create({
          document,
          state,
          host: () => elements.dossierContent,
          fetch: (...args) => window.fetch(...args),
          authoredLoreRows: () => (services.loreCatalogDomain.current()?.entries || [])
            .filter(row => row.category === 'creature'),
          openCreature: id => services.codexBestiaryDomain.open(id),
          newCreature: () => services.codexBestiaryDomain.fresh(),
          openSpecies: (id, options) => services.speciesEditorDomain.open(
            options?.authored ? 'edit' : 'duplicate', id, options),
          openGazetteer: id => services.gazetteerDomain.show(id),
          openLore: id => services.loreCatalogDomain.show({entry: id, edit: true}),
          showOnMap: async id => {
            await actions.switchTab('studio');
            return services.mapCatalogDomain.showSpecies(id);
          },
          announce: actions.announceInteraction,
        });
      }

      function composeCodexBestiaryDomain() {
        let bestiary = null;
        let wired = false;
        function mount() {
          const host = document.getElementById('codex-creature-editor-host');
          if (!host || !window.AtlasBestiary) return null;
          bestiary ||= window.AtlasBestiary.create({
            document,
            state,
            fetch: (...args) => window.fetch(...args),
            escapeHtml: actions.escapeHtml,
            openSpecies: id => services.gazetteerDomain.show(`species:${id}`),
            requestConfirmation: actions.requestConfirmation,
            previewCreature: (target, row) => services.speciesBrowserDomain.previewCreature(target, row),
            instance: 'codex',
          });
          if (!host.childElementCount) bestiary.mount(null, host);
          if (!wired) {
            wired = true;
            document.getElementById('codex-creature-editor-close')
              ?.addEventListener('click', () => document.getElementById('codex-creature-editor')?.close());
          }
          return bestiary;
        }
        return {
          open(id) {
            const editor = mount();
            document.getElementById('codex-creature-editor')?.showModal?.();
            return editor?.open(id);
          },
          fresh() {
            const editor = mount();
            document.getElementById('codex-creature-editor')?.showModal?.();
            return editor?.fresh();
          },
        };
      }

      function composeCodexContentDomain() {
        return window.AtlasCodexContent.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayUnit: actions.displayUnit,
          loadWorldExploration: actions.loadWorldExploration,
          setLoreOverlayEnabled: actions.setLoreOverlayEnabled,
          focusWorldMapCoordinate: actions.focusWorldMapCoordinate,
          openLoreFeature: actions.openLoreFeature,
          refreshWorldData: actions.refreshWorldData,
          saveNote: (slug, text, options) => services.loreEditorDomain.saveNote(slug, text, options),
          authoredLore: () => services.loreCatalogDomain.current(),
          renderActiveCodexView,
          renderWorldDashboard: actions.renderWorldDashboard,
          announceInteraction: actions.announceInteraction,
          requestTextInput: actions.requestTextInput,
          suggestNames: (id, onSelect) => services.nameByMeaningDomain.show(id, {generated: true, onSelect}),
          requestConfirmation: actions.requestConfirmation,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
        });
      }

      function composeCultureTreeDomain() {
        return window.AtlasCultureTree.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          announce: actions.announceInteraction,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeLexiconDomain() {
        return window.AtlasLexicon.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          announceInteraction: actions.announceInteraction,
          refreshWorldData: () => actions.refreshWorldData(),
          openGazetteer: id => services.gazetteerDomain.show(id),
          followJob: () => actions.restoreGenerationState(),
          openExternal: actions.openAppFile,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeLoreCatalogDomain() {
        return window.AtlasLoreCatalog.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          ensureTags: () => services.workspaceAssets.ensure('tags')
            .then(() => services.authorTagsDomain.load().catch(() => null)),
          authorTags: () => services.authorTagsDomain,
          openTag: id => services.authorTagsDomain.openTag(id),
          suggestNames: (draft, onSelect) => services.nameByMeaningDomain.showDraft(draft, onSelect),
          insertName: (input, name) => services.nameByMeaningDomain.insertInto(input, name),
          announce: actions.announceInteraction,
          confirm: actions.requestConfirmation,
          rerender: () => {
            if (['lore', 'overview', 'cultures', 'species', 'timeline', 'religions', 'places_of_power']
              .includes(state.activeCodexView)
              && document.getElementById('tab-dossier')?.classList.contains('active')) renderActiveCodexView();
          },
          openView: view => services.codexBrowserDomain.openView(view),
          openImported: (batch, page) => services.loreImportDomain.openMappedNote(batch, page),
          openGazetteer: id => openGazetteerEntry(id),
          importChanged: () => { services.codexBrowserDomain.aliasesChanged(); state.loreMapData = null; },
          refreshWorldData: () => actions.refreshWorldData(),
        });
      }

      function composeCodexBrowserDomain() {
        let history;
        let maps = null;
        const renderHistory = () => {
          history ||= window.AtlasCompendiumHistory.create({document, state, chronicle: services.chronicleDomain,
            host: elements.dossierContent, confirm: actions.requestConfirmation,
            related: target => services.codexBrowserDomain.renderMarkdown(target, services.codexContentDomain.relatedHistory())});
          history.render();
        };
        // The maps page reads the saved map catalogue and the Chronicle, and
        // keeps its era choice in this browser, by world (web/compendium-maps.js).
        const compendiumMaps = () => (maps ||= window.AtlasCompendiumMaps.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          escapeHtml: actions.escapeHtml,
          views: () => state.mapCatalog || [],
          groups: () => state.mapCatalogGroups || [],
          mapViewUrl: view => services.mapCatalogDomain?.mapViewUrl?.(view) || view?.url || '',
          thumbnailUrl: view => window.AtlasMapCatalog?.thumbnailUrl?.(state.activeWorldId, view) || '',
          keyColours: view => window.AtlasMapCatalog?.keyColours?.(view) || [],
          openMapView: viewId => {
            actions.switchTab('studio');
            services.mapCatalogDomain?.selectMapView?.(viewId);
          },
          openChronicleEra: async eraId => {
            await services.chronicleDomain.load();
            await actions.switchTab('chronicle');
            return services.chronicleDomain.selectEra(eraId, {readByEra: true});
          },
          announce: actions.announceInteraction,
        }));
        return window.AtlasCodexBrowser.create({
          document,
          state,
          loadWritingDesk: tab => tab === 'manuscript'
            ? actions.loadManuscript({force: true}) : actions.loadHistoricalMap({force: true}),
          continueWorld: () => services.libraryDomain.continueSummary(),
          openForWriting: id => actions.loadWorldIntoStudio(id, { fresh: true, restoreTab: false }),
          elements: {
            dossierContent: elements.dossierContent,
            codexSearchInput: elements.codexSearchInput,
            btnExportObsidianZip: elements.btnExportObsidianZip,
            btnExportScrivener: elements.btnExportScrivener,
            btnExportEllipsus: elements.btnExportEllipsus,
            btnImportWriting: elements.btnImportWriting,
            writingImportSource: elements.writingImportSource,
            writingImportFile: elements.writingImportFile,
            writingImportStatus: elements.writingImportStatus,
          },
          fetch: (...args) => window.fetch(...args),
          FileReader: window.FileReader,
          marked: window.marked,
          DOMParser: window.DOMParser,
          escapeHtml: actions.escapeHtml,
          decorateRenames: host => services.codexRenameDomain.decorate(host),
          decorateEdits: (host, view) => services.codexEditDomain.decorate(host, view),
          renderLoreCatalog: () => { services.loreCatalogDomain.init(); services.loreCatalogDomain.render(); },
          openLore: options => services.loreCatalogDomain.show(options),
          openTongueStudio: () => { services.lexiconDomain.init(); services.lexiconDomain.openStudio(); },
          navigated: view => {
            if (view === 'descriptions' || view === 'renames') services.codexBulkDescribeDomain.reset();
          },
          renderers: {
            // Read at render time: the pages load with the World workspace,
            // and a world's lore is only ever rendered after it has.
            overview: (...args) => services.codexContentDomain.overview(...args),
            questions: (...args) => services.codexContentDomain.questions(...args),
            notes: (...args) => services.codexContentDomain.notes(...args),
            cultures: (...args) => services.codexContentDomain.cultures(...args),
            religions: (...args) => services.codexContentDomain.religions(...args),
            trade: lore => services.codexContentDomain.tradeDocument(lore),
            places_of_power: (...args) => services.codexContentDomain.places(...args),
            story_hooks: (...args) => services.codexContentDomain.hooks(...args),
            names: (_lore, world) => services.codexContentDomain.namesDocument(world),
          },
          renderHistory,
          renderTags: () => {
            const domain = services.authorTagsDomain;
            try { domain.render(); } catch (_) { /* the page loads its script on first use */ }
          },
          renderMaps: () => compendiumMaps().render(),
          renderWorldReference: options => renderWorldReference(options),
          renderLoreImport: () => services.loreImportDomain.render(),
          renderYourPages: () => services.liveVaultDomain.renderPages(),
          renderBulkRename: () => { services.codexBulkDescribeDomain.init(); services.codexBulkDescribeDomain.render(); },
          renderLexicon: () => { services.lexiconDomain.init(); services.lexiconDomain.render(); },
          renderCultureTree: () => { services.cultureTreeDomain.init(); services.cultureTreeDomain.render(); },
          renderSpecies: () => { services.speciesBrowserDomain.init(); services.speciesBrowserDomain.render(); },
          renderBulkDescribe: () => { services.codexBulkDescribeDomain.init(); services.codexBulkDescribeDomain.render(); },
          renderLands: renderLandsView,
          renderGazetteer: () => services.gazetteerDomain.render(),
          renderRelationsGraph: () => services.relationsGraphDomain.render(),
          renderReaderPacket: () => services.readerPacketDomain.render(),
          renderNarrativeImpact: () => { services.narrativeImpactDomain.reset(); services.narrativeImpactDomain.render(); },
          primeGazetteer: () => services.gazetteerDomain.prime(),
          decoratePage: (host, view) => {
            services.codexContentDomain.syncAnswerActions(host);
            services.gazetteerDomain.decoratePage(host, view);
          },
          resolveGazetteer: title => services.gazetteerDomain.resolveName(title),
          openGazetteer: id => services.gazetteerDomain.show(id),
          activeEntry: () => services.gazetteerDomain?.view?.entryId,
          entryName: id => services.gazetteerDomain?.view?.index?.entries?.find(entry => entry.id === id)?.name,
          openGazetteerName: title => services.gazetteerDomain.showName(title),
          browseGazetteerKind: kind => services.gazetteerDomain.browseKind(kind),
          openImportedPage: (batch, page) => services.loreImportDomain.openMappedNote(batch, page),
          showAuthorQuestionOnMap: (...args) => services.codexContentDomain.showQuestionOnMap(...args),
          openAuthorQuestionEditor: (...args) => services.codexContentDomain.openQuestionEditor(...args),
          handleInlineAnswer: (action, id) => services.codexContentDomain.handleInlineAnswer(action, id),
          openCanonPlace: () => {
            const place = state.canonPlace;
            if (!place || place.worldId !== state.activeWorldId) return;
            actions.focusWorldMapCoordinate(place.latitude, place.longitude, 'relief', false);
            actions.inspectMapCell(place.latitude, place.longitude, { focusSection: 'cell-section-why-here' });
          },
          announce: actions.announceInteraction,
          openExternal: actions.openAppFile,
          switchTab: actions.switchTab,
        });
      }

      function composeGazetteerDomain() {
        return window.AtlasGazetteer.create({
          refreshWorldData: () => actions.refreshWorldData(),
          document,
          state,
          elements: { dossierContent: elements.dossierContent },
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          ensureTags: () => services.workspaceAssets.ensure('tags')
            .then(() => services.authorTagsDomain.load().catch(() => null)),
          authorTags: () => services.authorTagsDomain,
          openTag: id => services.authorTagsDomain.openTag(id),
          selectView: view => services.codexBrowserDomain.openView(view),
          switchTab: actions.switchTab,
          focusMap: (latitude, longitude, marker) =>
            actions.focusWorldMapCoordinate(latitude, longitude, 'relief', true, marker),
          showSpecies: async id => {
            await actions.switchTab('studio');
            return services.mapCatalogDomain.showSpecies(id);
          },
          // A volcano's page wakes it in the Cataclysm Lab on the World map.
          wakeVolcano: async site => {
            await actions.switchTab('studio');
            return services.cataclysmLabDomain.wake(site);
          },
          makeCapital: async (worldId, nation, settlement) => {
            await services.nationsPanel.ensure?.();
            if (state.activeWorldId !== worldId) return null;
            return services.nationsPanel.makeCapital(nation, settlement);
          },
          copyText: text => navigator.clipboard.writeText(text),
          announce: actions.announceInteraction,
          renderMarkdown: (target, markdown) => services.codexBrowserDomain.renderMarkdown(target, markdown),
          openInManuscript: async id => {
            await actions.switchTab('manuscript');
            return services.manuscriptDomain.openGazetteerEntry(id, { reveal: true });
          },
          openChildMap: (id, name, control) => services.regionalProjectsDomain.openRegion(id, name, control),
          writeLore: entry => services.loreCatalogDomain.show({ compose: { scope: { entries: [entry] } } }),
          editEntry: (edit, dossier) => {
            if (edit.lore) services.loreCatalogDomain.show({ entry: edit.lore, edit: true });
            else if (edit.lore_new) services.loreCatalogDomain.show({ compose: { scope: edit.lore_new } });
            else actions.openDescribeSheet({ bucket: edit.bucket, id: edit.id,
                                     from: { view: 'gazetteer', label: dossier?.name || 'the dossier' } });
          },
          openDescribeAll: bucket => actions.openDescribeSheet({ bucket,
            from: { view: 'gazetteer', label: t('the Gazetteer') } }),
          openNations: () => actions.openNationsPanel(),
          decorateRenames: host => services.codexRenameDomain.decorate(host),
          openChronicleEvent: (id, branch) => openSearchResult({ type: 'chronicle', event: id, branch }),
        });
      }

      function openGazetteerEntry(id) {
        return services.gazetteerDomain.show(id);
      }

      /* Where one of the command palette's world-search answers is kept
         (world/omni_search.py `open`): a chapter at its passage, a Chronicle
         event or era, a saved view, a story canvas at its card, or a city in
         the city builder at its street, inn or shop. */
      async function openSearchResult(target = {}) {
        const worldId = state.activeWorldId;
        if (!worldId) return false;
        const still = () => state.activeWorldId === worldId;
        if (target.type === 'gazetteer') return openGazetteerEntry(target.id);
        if (target.type === 'tag') {
          await services.workspaceAssets.ensure('tags');
          if (!still()) return false;
          await services.authorTagsDomain.load().catch(() => null);
          if (!still()) return false;
          await actions.switchTab('dossier');
          if (!still()) return false;
          await services.codexBrowserDomain.openView('tags');
          if (!still()) return false;
          services.authorTagsDomain.openTag(target.id);
          return true;
        }
        if (target.type === 'chapter') {
          await services.workspaceAssets.ensure('manuscript');
          if (!still() || !await services.manuscriptDomain.flush()) return false;
          if (!await services.manuscriptDomain.load({ force: true }) || !still()) return false;
          await actions.switchTab('manuscript');
          if (!await services.manuscriptDomain.openChapter(target.book, target.chapter) || !still()) return false;
          if (target.scene) services.manuscriptDomain.selectScene(target.scene, { reveal: true });
          const surface = services.manuscriptDomain.surface?.();
          if (target.find && surface?.findNext) {
            // The passage: that word's match, counted as Find counts them.
            const word = String(target.find).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const pattern = new RegExp(`(?<![\\p{L}\\p{N}_])${word}`, 'giu');
            const times = Math.max(0, Math.min(Number(target.occurrence) || 0, 5000));
            for (let i = 0; i <= times; i += 1) surface.findNext(pattern, { fromStart: i === 0 });
          }
          return true;
        }
        if (target.type === 'chronicle') {
          await services.workspaceAssets.ensure('chronicle');
          if (!still()) return false;
          if (target.event) await services.chronicleDomain.openEvent(target.event, target.branch || 'canon');
          else if (Number.isFinite(target.year)) await services.chronicleDomain.openYear(target.year, target.branch || 'canon');
          if (still()) await actions.switchTab('chronicle');
          return still();
        }
        if (target.type === 'view') {
          await actions.switchTab('studio');
          return still() && services.savedMapViewsDomain.openSaved(target.id);
        }
        if (target.type === 'canvas') {
          await services.workspaceAssets.ensure('story-canvas');
          if (!still()) return false;
          return window.AtlasStoryCanvas.open({
            document, worldId, from: 'write', player: Boolean(state.campaignPlayerMode),
            openEntry: id => openGazetteerEntry(id), board: target.board, card: target.card,
          });
        }
        if (target.type === 'city') {
          const query = { world_id: worldId, place: String(target.place || ''), find: String(target.find || '') };
          if (target.near) query.near = String(target.near);
          return services.embeddedPagesDomain.open(`/city-builder.html?${new URLSearchParams(query).toString()}`);
        }
        return false;
      }

      function setupCodexBrowser() {
        return services.codexBrowserDomain.init();
      }

      function renderActiveCodexView() {
        return services.codexBrowserDomain.render();
      }

      /* One World reference page (UF20): the charts, the facts and the
         physical dossier each keep their own controller, mounted in their
         own section. The selected section travels with the state so an old
         door, a Back entry or the section finder lands where it names. */
      function renderWorldReference(options = {}) {
        const host = elements.dossierContent;
        const Reference = window.AtlasWorldReference;
        if (!host || !Reference) return null;
        const page = Reference.create({
          document,
          state,
          host,
          renderCharts: sectionHost => window.AtlasWorldCharts
            ?.create({document, state, fetch: (...args) => window.fetch(...args),
                      host: () => sectionHost, headingLevel: 2})
            .render(),
          renderFacts: sectionHost => window.AtlasWorldFacts?.instance
            ?.renderCompendium(sectionHost, {headingLevel: 2}),
          renderDossier: (sectionHost, markdown) => {
            services.codexBrowserDomain.renderMarkdown(sectionHost, markdown || '');
            services.codexRenameDomain.decorate(sectionHost);
          },
        });
        return page.render(options.section || state.codexWorldSection || 'charts', options);
      }

      function openCodexArticle(title) {
        return services.codexBrowserDomain.openArticle(title);
      }

      function openCodexView(view, options) {
        return options
          ? services.codexBrowserDomain.openView(view, options)
          : services.codexBrowserDomain.openView(view);
      }

      function setupLandsBrowser() {
        return services.landsBrowserDomain.init();
      }

      function retryLandGazetteer() {
        return services.landsBrowserDomain.retry();
      }

      async function loadLandGazetteer(force = false) {
        return services.landsBrowserDomain.load(force);
      }

      async function loadLandRegionDetail(regionId) {
        return services.landsBrowserDomain.loadRegion(regionId);
      }

      function openLandRegion(regionId) {
        return services.landsBrowserDomain.openRegion(regionId);
      }

      function showLandRegionPage(regionId) {
        return services.landsBrowserDomain.showRegionPage(regionId);
      }

      function renderLandsView() {
        return services.landsBrowserDomain.render();
      }

      function setupCodexContent() {
        return services.codexContentDomain.init();
      }

      function generateOverviewMarkdown(lore) {
        return services.codexContentDomain.overview(lore);
      }

      function generateAuthorQuestionsMarkdown(lore) {
        return services.codexContentDomain.questions(lore);
      }

      function generateCulturesMarkdown(lore) {
        return services.codexContentDomain.cultures(lore);
      }

      function generateTimelineMarkdown(lore) {
        return services.codexContentDomain.timeline(lore);
      }

      function generateReligionsMarkdown(lore) {
        return services.codexContentDomain.religions(lore);
      }

      function generateTradeMarkdown(lore) {
        return services.codexContentDomain.trade(lore);
      }

      function generatePlacesMarkdown(lore) {
        return services.codexContentDomain.places(lore);
      }

      function generateHooksMarkdown(lore) {
        return services.codexContentDomain.hooks(lore);
      }

      function generateNamingStudio(world) {
        return services.codexContentDomain.names(world);
      }

      async function showAuthorQuestionOnMap(questionId) {
        return services.codexContentDomain.showQuestionOnMap(questionId);
      }

      function openAuthorQuestionEditor(questionId) {
        return services.codexContentDomain.openQuestionEditor(questionId);
      }

      async function applySuggestedNameBatch() {
        return services.codexContentDomain.applySuggestedNameBatch();
      }

      async function lockName(entityId, suggested) {
        return services.codexContentDomain.lockName(entityId, suggested);
      }

      async function renameCanonicalNameFromMap(entityId, currentName) {
        const selected = await services.codexContentDomain.lockName(
          entityId, undefined, {
            title: currentName ? t('Rename {name}', { name: currentName }) : t('Rename feature'),
            description: 'This becomes the canonical name in maps, lore, search, handbooks and exports. Labelled raster maps are marked for refresh.',
            initial: currentName || '',
            confirmLabel: 'Rename everywhere',
          });
        if (selected && actions.currentMapView()?.dynamic) actions.refreshActiveDynamicMap();
        return selected;
      }

      return {
        composeRelationsGraphDomain,
        composeAuthorTagsDomain,
        composeLandsBrowserDomain,
        composeSpeciesBrowserDomain,
        composeCodexBestiaryDomain,
        composeCodexContentDomain,
        composeCultureTreeDomain,
        composeLexiconDomain,
        composeLoreCatalogDomain,
        composeCodexBrowserDomain,
        composeGazetteerDomain,
        openGazetteerEntry,
        openSearchResult,
        setupCodexBrowser,
        renderActiveCodexView,
        renderWorldReference,
        openCodexArticle,
        openCodexView,
        setupLandsBrowser,
        retryLandGazetteer,
        loadLandGazetteer,
        loadLandRegionDetail,
        openLandRegion,
        showLandRegionPage,
        renderLandsView,
        setupCodexContent,
        generateOverviewMarkdown,
        generateAuthorQuestionsMarkdown,
        generateCulturesMarkdown,
        generateTimelineMarkdown,
        generateReligionsMarkdown,
        generateTradeMarkdown,
        generatePlacesMarkdown,
        generateHooksMarkdown,
        generateNamingStudio,
        showAuthorQuestionOnMap,
        openAuthorQuestionEditor,
        applySuggestedNameBatch,
        lockName,
        renameCanonicalNameFromMap,
      };
    }
    return { create };
}));

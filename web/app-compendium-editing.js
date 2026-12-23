/* Application compendium-editing composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCompendiumEditing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;

      function composeLoreEditorDomain() {
        return window.AtlasLoreEditor.create({
          document,
          state,
          elements,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          updateActiveWorldBadge: actions.updateActiveWorldBadge,
          renderActiveCodexView: actions.renderActiveCodexView,
          renderWorldDashboard: actions.renderWorldDashboard,
          loadMapCatalog: () => actions.loadMapCatalog(),
          refreshLoreMap: async () => { state.loreMapData = null; await actions.loadWorldExploration({force: true}); },
          pauseMapDrawing: () => services.mapDetailDomain.pause(),
          announceInteraction: actions.announceInteraction,
          followJob: (worldId, options) => actions.pollGenerationLogs(worldId, options),
          answersRead: () => services.codexContentDomain.syncAnswerActions(),
          refreshAtlasLabels: options => services.atlasPlateBrowserDomain.refreshLabels({ ...options, background: true }),
          openExternal: actions.openAppFile,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          // Natural regions are the Lands browser's; the editor borrows its
          // gazetteer, grouping and labels rather than keeping a second copy.
          landRegions: () => state.landGazetteer?.report?.regions || [],
          groupLandRegions: regions => services.landsBrowserDomain.groupRegions(regions),
          landformLabel: key => services.landsBrowserDomain.landformLabel(key),
          loadLandGazetteer: () => services.landsBrowserDomain.load(),
          suggestNames: (entity, onSelect) => services.nameByMeaningDomain.assist(entity, onSelect),
          suggestDraftName: (draft, onSelect) => services.nameByMeaningDomain.showDraft(draft, onSelect),
          insertName: (input, name) => services.nameByMeaningDomain.insertInto(input, name),
          keepSuggestedName: candidate => services.codexContentDomain.lockName(candidate.entityId, candidate.name,
            {meaning: candidate.meaning, keepView: true}),
          invalidateLands: () => {
            state.landGazetteer = null;
            state.landGazetteerLoadingWorldId = null;
            state.landRegionDetails = new Map();
            state.landRegionLoading = new Set();
          },
        });
      }

      function composeArmsEditorDomain() {
        return window.AtlasArmsEditor.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
        });
      }

      function composeLineageEditorDomain() {
        return window.AtlasLineageEditor.create({document, state,
          fetch: (...args) => window.fetch(...args), escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
          suggestName: (draft, onSelect) => services.nameByMeaningDomain.showDraft(draft, onSelect),
        });
      }

      function composeFlagEditorDomain() {
        return window.AtlasFlagEditor.create({document, state,
          fetch: (...args) => window.fetch(...args), escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
        });
      }

      function composeDiplomacyEditorDomain() {
        return window.AtlasDiplomacyEditor.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
        });
      }

      function composeProvinceEditorDomain() {
        return window.AtlasProvinceEditor.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
          fetch: (...args) => window.fetch(...args),
          openChildMap: (id, name, control) => services.regionalProjectsDomain.openRegion(id, name, control),
          showBorders: async () => {
            await actions.switchTab('studio');
            actions.selectMapView('realms');
            await services.politicalLayersDomain.showHierarchy();
            const menu = document.getElementById('map-view-menu');
            if (menu) menu.open = true;
          },
          changed: () => { state.loreMapData = null; actions.renderLoreOverlay(); actions.loadWorldExploration({ force: true }); },
        });
      }

      function composeRegimentEditorDomain() {
        return window.AtlasRegimentEditor.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
          changed: () => { state.loreMapData = null; actions.renderLoreOverlay(); actions.loadWorldExploration({ force: true }); },
        });
      }

      /* One wildlife editor for the whole page: the map's legend and the
         Compendium's Species tab open the same dialog, so a save is handled
         once. Its callbacks read their per-open onApply from here. */
      function composeSpeciesEditorDomain() {
        let editor = null;
        let pending = null;
        function open(action, key, options = {}) {
          if (!state.activeWorldId || !window.AtlasAuthorSpecies) return null;
          pending = options || null;
          editor ||= window.AtlasAuthorSpecies.create({
            document,
            worldId: () => state.activeWorldId,
            request: (...args) => window.fetch(...args),
            escapeHtml: actions.escapeHtml,
            onApply: async (id, selected, saved) => {
              if (saved?.species) {
                document.dispatchEvent(new CustomEvent('atlas:wildlife-saved', {
                  detail: {worldId: id, species: saved.species, selected},
                }));
              }
              if (saved?.lore_changed) {
                state.loreMapData = null;
                actions.renderLoreOverlay();
                actions.loadWorldExploration({ force: true });
              }
              if (saved?.incomplete?.length) {
                actions.announceInteraction?.('failed', saved.incomplete.join(' '));
              }
              const after = pending?.onApply;
              pending = null;
              return after ? after(id, selected, saved) : null;
            },
            onBiome: state.activeWorldData?.flat_world ? null
              : signature => services.climateLabDomain?.openBiomeEditor?.(signature),
            onSignatureEdit: (...args) => services.climateLabDomain?.rebuildForSignatureEdit?.(...args),
          });
          return editor?.open(action, key, Boolean(options.broadRange)) ?? null;
        }
        return {open};
      }

      function composePlaceCanonDomain() {
        return window.AtlasPlaceCanon.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          fields: window.AtlasCodexBulkDescribe.FIELDS,
          save: label => services.loreEditorDomain.save(label),
          load: () => services.loreEditorDomain.load(),
          openDossier: id => actions.openGazetteerEntry(id),
          nameByMeaning: id => services.nameByMeaningDomain.show(id),
        });
      }
      function composeNameByMeaningDomain() {
        return window.AtlasNameByMeaning.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          fetch: (...args) => window.fetch(...args),
          choose: (entityId, name, meaning, language) => services.codexContentDomain.lockName(entityId, name, {meaning, language}),
        });
      }

      function composeMarketEditorDomain() {
        return window.AtlasMarketEditor.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          save: label => services.loreEditorDomain.save(label),
          fetch: (...args) => window.fetch(...args),
          changed: () => { state.loreMapData = null; actions.renderLoreOverlay(); actions.loadWorldExploration({ force: true }); },
        });
      }

      function composeCodexRenameDomain() {
        return window.AtlasCodexRename.create({
          document,
          state,
          renameEntity: (bucket, target, name, currentName, suggestion) =>
            suggestion?.entityId && bucket !== 'regions'
              ? services.codexContentDomain.lockName(suggestion.entityId, name, {meaning: suggestion.meaning, keepView: true})
              : services.loreEditorDomain.rename(bucket, target, name, currentName),
          suggestionEntity: entity => services.nameByMeaningDomain.resolve(entity) || entity,
          suggestNames: (id, onSelect) => typeof id === 'string'
            ? services.nameByMeaningDomain.show(id, {generated: true, onSelect})
            : services.nameByMeaningDomain.assist(id, onSelect),
        });
      }

      function composeNotesInboxDomain() {
        return window.AtlasNotesInbox.create({document, state, window,
          fetch: (...args) => window.fetch(...args), vault: () => services.vaultSyncDomain});
      }

      function composeLiveVaultDomain() {
        return window.AtlasLiveVault.create({document, state, window,
          fetch: (...args) => window.fetch(...args),
          host: () => document.getElementById('dossier-content'),
          renderMarkdown: (target, markdown) => services.codexBrowserDomain.renderMarkdown(target, markdown),
          changed: async () => { await loadLoreOverrides(); await refreshWorldData(); },
        });
      }

      function composeSyncSafetyDomain() {
        return window.AtlasSyncSafety.create({document, state, fetch: (...args) => window.fetch(...args),
          changed: async () => { await loadLoreOverrides(); await refreshWorldData(); },
        });
      }

      function composeVaultSyncDomain() {
        return window.AtlasVaultSync.create({
          document, state, escapeHtml: actions.escapeHtml, fetch: (...args) => window.fetch(...args),
          changed: async () => { await loadLoreOverrides(); await refreshWorldData(); },
        });
      }

      function composeLoreImportDomain() {
        return window.AtlasLoreImport.create({
          document, state, fetch: (...args) => window.fetch(...args),
          openCodexArticle: title => services.codexBrowserDomain.openArticle(title),
          aliasesChanged: () => { services.codexBrowserDomain.aliasesChanged(); services.loreCatalogDomain.invalidate(); },
          openImportView: () => services.codexBrowserDomain.openView('lore_import'),
          loadScopeTargets: () => services.loreCatalogDomain.loadTargets(),
          locationsChanged: () => { state.loreMapData=null; elements.loreFeatureCard?.classList.add('hidden'); actions.renderLoreOverlay(); actions.loadWorldExploration({force:true}); },
          showNoteMap: async (point, featureId) => {
            const world=state.activeWorldId;
            await actions.loadWorldExploration({force:true});
            if(state.activeWorldId!==world)return;
            state.loreOverlayCategories.add('imported_notes');
            actions.setLoreOverlayEnabled(true);
            actions.focusWorldMapCoordinate(point.lat,point.lon,'relief',false);
            actions.openLoreFeature(featureId);
          },
          // Imported pages may embed their batch's image attachments, restored as
          // trusted figures from this world's own files.
          renderMarkdown: (host, text, actions, figures) =>
            services.codexBrowserDomain.renderMarkdown(host, text, actions, figures),
        });
      }

      function composeCodexBulkRenameDomain() {
        return window.AtlasCodexBulkRename.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          announceInteraction: actions.announceInteraction,
          refreshWorldData: options => refreshWorldData(options),
          suggestNames: (id, onSelect) => services.nameByMeaningDomain.show(id, {generated: true, onSelect}),
        });
      }

      function composeCodexBulkDescribeDomain() {
        return window.AtlasCodexBulkDescribe.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          fetch: (...args) => window.fetch(...args),
          host: () => elements.dossierContent,
          announceInteraction: actions.announceInteraction,
          refreshWorldData: () => refreshWorldData(),
          insertName: (input, name) => services.nameByMeaningDomain.insertInto(input, name),
          suggestNames: (id, onSelect) => services.nameByMeaningDomain.show(id, {generated: true, onSelect}),
          openView: view => services.codexBrowserDomain.openView(view),
        });
      }

      function composeCodexEditDomain() {
        return window.AtlasCodexEdit.create({
          document,
          state,
          describe: window.AtlasCodexBulkDescribe,
          openDescribe: target => openDescribeSheet(target),
          openTradeRoutes: async () => {
            await actions.switchTab('studio');
            window.AtlasTradeFlows?.open({ tab: 'routes' });
          },
          showPower: async entry => {
            const worldId = state.activeWorldId;
            await actions.switchTab('studio');
            if (state.activeWorldId !== worldId) return;
            actions.selectMapView('relief');
            await services.worldExplorationDomain.load();
            if (state.activeWorldId !== worldId) return;
            services.worldExplorationDomain.setCategory('wonders', true);
            const id = entry.id.replace(/^poi_/, 'P');
            const marker = state.loreMapData?.features?.find(row => row.power_id === id);
            if (!marker) return;
            actions.focusWorldMapCoordinate(marker.lat, marker.lon, 'relief', false);
            actions.openLoreFeature(marker.id);
          },
          openLore: options => services.loreCatalogDomain.show(options),
          openLoreEditor: openLoreEditorAt,
          openMarketPriceInput,
          addFaith: async opener => {
            await services.lineageEditorDomain.load();
            const kind = document.getElementById('le-tree-kind');
            if (!kind || !opener.isConnected) return;
            kind.value = 'religions';
            kind.dispatchEvent(new Event('change', {bubbles: true}));
            openLoreEditorAt('le-tree-name', opener);
          },
          openNations: () => actions.openNationsPanel(),
        });
      }

      async function openDescribeSheet({ bucket, id = '', from = null } = {}) {
        if (id && ['settlements', 'realms', 'tongues'].includes(bucket) && services.gazetteerDomain?.editPage) {
          const worldId = state.activeWorldId;
          const entry = bucket === 'settlements' ? 'cities:' + id : bucket === 'tongues' ? 'tongues:' + id : id;
          const opened = await services.gazetteerDomain.editPage(entry, bucket === 'realms' ? 'realm' : '', from);
          if (opened || worldId !== state.activeWorldId) return;
        }
        services.codexBrowserDomain.openView('descriptions');
        services.codexBulkDescribeDomain.init();
        services.codexBulkDescribeDomain.focus({ bucket, id, from });
      }

      function openLoreEditorAt(fieldId, opener = null) {
        const field = document.getElementById(fieldId);
        openLoreEditorField(field, opener);
      }

      function openLoreEditorField(field, opener) {
        const editor = document.getElementById('lore-editor');
        const section = field?.closest('.le-group');
        if (!editor || !section) return;
        section.dispatchEvent(new CustomEvent('atlas:lore-section-request', {bubbles: true, detail: {opener}}));
        editor.open = true;
        for (let parent = field.parentElement; parent && parent !== editor; parent = parent.parentElement) {
          if (parent.tagName === 'DETAILS') parent.open = true;
        }
        field.scrollIntoView({ block: 'center' });
        field.focus({ preventScroll: true });
      }

      async function openMarketPriceInput(input, opener) {
        const field = () => {
          if (input === 'name') return document.getElementById('le-currency-name');
          if (input === 'scale') return document.getElementById('le-currency-scale');
          return [...document.querySelectorAll('#le-currency-bases [data-currency-basis]')]
            .find(box => `lot:${box.dataset.currencyBasis}` === input);
        };
        if (!field()) await services.marketEditorDomain.render();
        if (opener.isConnected) openLoreEditorField(field(), opener);
      }

      async function openPoliticalDivisions() {
        const cell = state.mapSelection;
        let selectedName = cell?.realm;
        // Single clicks select a point without opening the full inspector.
        if (!selectedName && Number.isFinite(cell?.lat) && Number.isFinite(cell?.lon)) {
          const id = state.activeWorldId;
          const query = new URLSearchParams({lat:cell.lat, lon:cell.lon});
          try {
            const reply = await window.fetch('/api/worlds/' + encodeURIComponent(id) + '/cell?' + query);
            if (reply.ok) selectedName = (await reply.json()).civilization?.realm;
          } catch { /* Offline: still open the realm list. */ }
          if (state.activeWorldId !== id || state.mapSelection !== cell) return;
        }
        await actions.switchTab('dossier');
        await services.loreEditorDomain.load();
        await services.provinceEditorDomain.render();
        const realm = document.getElementById('le-provinces-realm');
        const match = realm && [...realm.options].find(option => option.textContent === selectedName);
        if (match) {
          realm.value = match.value;
          realm.dispatchEvent(new Event('change',{bubbles:true}));
        }
        openLoreEditorAt('le-provinces-realm');
        if (realm && !document.getElementById('divisions-back')) {
          const back = document.createElement('button');
          back.id = 'divisions-back';
          back.dataset.tip = window.AtlasInterfaceLanguage.t('Return to the world map.');
          back.type = 'button';
          back.className = 'text-btn';
          back.dataset.i18n = 'Back to map';
          back.textContent = window.AtlasInterfaceLanguage.t('Back to map');
          back.addEventListener('click', () => actions.switchTab('studio'));
          realm.closest('label').before(back);
        }
      }

      /* The Lore editor's realm quick edit, opened on one realm: what the
         Nations panel's Describe opens. */
      async function openRealmQuickEdit(loreId) {
        await actions.switchTab('dossier');
        await services.loreEditorDomain.load();
        const select = document.getElementById('le-realm-select');
        if (select && [...select.options].some(option => option.value === loreId)) {
          select.value = loreId;
          select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        openLoreEditorAt('le-realm-motto');
      }

      async function loadLoreOverrides() {
        return services.loreEditorDomain.load();
      }

      async function refreshWorldData(options) {
        return services.loreEditorDomain.refreshWorldData(options);
      }

      function setupLoreEditor() {
        return services.loreEditorDomain.init();
      }

      return {
        composeLoreEditorDomain,
        composeArmsEditorDomain,
        composeLineageEditorDomain,
        composeSpeciesEditorDomain,
        composeFlagEditorDomain,
        composeDiplomacyEditorDomain,
        composeProvinceEditorDomain,
        composeRegimentEditorDomain,
        composePlaceCanonDomain,
        composeNameByMeaningDomain,
        composeMarketEditorDomain,
        composeCodexRenameDomain,
        composeVaultSyncDomain,
        composeNotesInboxDomain, composeLiveVaultDomain, composeSyncSafetyDomain,
        composeLoreImportDomain,
        composeCodexBulkRenameDomain,
        composeCodexBulkDescribeDomain,
        composeCodexEditDomain,
        openDescribeSheet,
        openLoreEditorAt,
        openPoliticalDivisions,
        openRealmQuickEdit,
        loadLoreOverrides,
        refreshWorldData,
        setupLoreEditor,
      };
    }
    return { create };
}));

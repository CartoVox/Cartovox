/* Guide handoffs enter existing controllers; the guide owns no author data. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppMakeGuides = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({state, services, actions}) {
    function composeMakeGuidesDomain() {
      const node = id => document.getElementById(id);
      function reveal(id) {
        const target = node(id);
        if (!target) throw Error(t('This tool could not be opened. Try its workspace again.'));
        for (let parent = target.parentElement; parent; parent = parent.parentElement) {
          if (parent.tagName === 'DETAILS') parent.open = true;
          if (parent.classList.contains('is-panel-collapsed')) {
            parent.querySelector(':scope > .panel-collapse-bar .panel-collapse-toggle')?.click();
          }
        }
        target.scrollIntoView({block:'nearest'}); target.focus({preventScroll:true});
      }
      async function openTarget(action, worldId, isCurrent = () => true) {
        if (action === 'library' || action === 'create') {
          await actions.switchTab(action === 'library' ? 'archive' : 'explorer'); return;
        }
        let navigation = state.primaryNavigationRevision || 0;
        function current() {
          if (!isCurrent() || state.activeWorldId !== worldId || (state.primaryNavigationRevision || 0) !== navigation) {
            const error = Error(t('You changed worlds or workspaces.')); error.name = 'AbortError'; throw error;
          }
        }
        async function move(tab, options) {
          current();
          const pending = actions.switchTab(tab, options);
          navigation = state.primaryNavigationRevision || 0;
          await pending; current();
          if (!node(`tab-${tab}`)?.classList.contains('active')) throw Error(t('The workspace could not be opened. Try again.'));
        }
        try {
          current();
          // For the table's town, room and session routes open the studio
          // tabs, at this world.
          const studio = {'town-plan':'/city-builder.html', 'scene-library':'/scene-studio.html',
            'scene-new':'/scene-studio.html', 'table-open':'/tabletop.html'}[action];
          if (studio) {
            const query = new URLSearchParams({world_id:worldId});
            if (action === 'scene-new') query.set('start', 'blank');
            if (!await services.embeddedPagesDomain.open(`${studio}?${query}`)) {
              throw Error(t('Save or finish the open studio, then follow this step again.'));
            }
            return;
          }
          if (action === 'campaign-open') {
            await services.workspaceAssets.ensure('world'); current();
            await move('campaign'); return;
          }
          if (action.startsWith('chapter-')) {
            await services.workspaceAssets.ensure('manuscript'); current();
            const manuscript = services.manuscriptDomain;
            const loaded = await manuscript.load(); current();
            if (!loaded) throw Error(t('The book could not be loaded. Try opening the writing desk again.'));
            await move('manuscript');
            manuscript.setFocus(false);
            if (action === 'chapter-import') {
              node('manuscript-import-book').click();
              return;
            }
            if (manuscript.writeState() !== 'writing') {
              reveal(manuscript.writeState() === 'no-book' ? 'manuscript-new-book' : 'manuscript-new-chapter'); return;
            }
            if (action === 'chapter-map') {
              await manuscript.setReading(false); current();
              await manuscript.loadFigures(); current(); reveal('manuscript-figure');
            } else if (action === 'chapter-read') {
              if (!await manuscript.setReading(true)) throw Error(t('The book preview could not be opened. Check the writing desk and try again.'));
              current(); reveal('manuscript-read-toggle');
            } else if (action === 'chapter-export') {
              await manuscript.setReading(false); current(); reveal('manuscript-export');
            } else reveal('manuscript-book-select');
            return;
          }
          await services.workspaceAssets.ensure('world'); current();
          if (action === 'region-edit') {
            await move('region-project', {refresh:true});
            const library = node('region-project-library');
            if (library) { library.open = true; library.scrollIntoView({block:'nearest'}); }
            reveal('region-project-select');
            return;
          }
          await move('studio');
          if (action === 'region-pick') {
            services.worldExplorationDomain.setRegionArmed(true);
            reveal('map-viewport'); return;
          }
          if (action === 'region-export') {
            await services.regionalProjectsDomain.load(); current();
            const project = services.regionalProjectsDomain.active();
            services.mapExportsDomain.showHexSetup(null, {projectId:project?.id});
            reveal('hexcrawl-region'); return;
          }
          if (action === 'sea-chart') { services.mapExportsDomain.showSeaChartSetup(); return; }
          if (action === 'atlas-export') {
            await services.mapExportsDomain.exportPdfAtlas(); current(); reveal('atlas-pdf-page'); return;
          }
          await services.workspaceAssets.ensure('render'); current();
          if (!node('render-studio').open) node('btn-open-render').click();
          const task = {'artwork-look':'look','artwork-edit':'artwork','artwork-export':'export'}[action];
          node(`render-task-${task}`).click(); reveal(`render-task-${task}`);
        } catch (error) {
          current();
          throw error;
        }
      }
      const guides = window.AtlasMakeGuides.create({document, state, escapeHtml:actions.escapeHtml,
        openWorkspace: () => actions.switchTab('make'),
        flush: async () => await services.manuscriptDomain.flush() && await services.renderStudioDomain.flush(), openTarget});
      return {...guides, openBookTransfer: action => openTarget(action, state.activeWorldId)};
    }
    return {composeMakeGuidesDomain};
  }
  return {create};
}));

/* CartoVox map, provenance, scientific, and project export ownership. */
(function attachAtlasMapExports(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapExports = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapExportsModule() {
    'use strict';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      // Direct aliases keep all routes visible to endpoint governance.
      const request = context.fetch;
      const openExternal = context.openExternal;
      const urlApi = context.URL || {};
      const listeners = [];
      let initialized = false;
      let operationVersion = 0;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        context.setupMapCatalog?.();
        listen(node('btn-export-dropdown'), 'click', toggleMenu);
        listen(doc, 'click', closeMenu);
        listen(node('btn-dl-mercator'), 'click', exportMercator);
        listen(node('btn-dl-equal-earth'), 'click', event =>
          exportProjection(event, 'equal-earth'));
        listen(node('btn-dl-mollweide'), 'click', event =>
          exportProjection(event, 'mollweide'));
        listen(node('btn-dl-robinson'), 'click', event =>
          exportProjection(event, 'robinson'));
        listen(node('btn-dl-gott'), 'click', event =>
          exportProjection(event, 'gott'));
        listen(node('btn-dl-tectonics'), 'click', downloadTectonics);
        listen(node('btn-dl-orbit'), 'click', downloadOrbit);
        listen(node('btn-dl-health'), 'click', downloadHealth);
        listen(node('btn-download-map-provenance'), 'click',
          downloadMapProvenance);
        listen(node('btn-dl-svg'), 'click', exportSvg);
        listen(node('btn-dl-geojson'), 'click', exportGeoJson);
        listen(node('btn-dl-stl'), 'click', event => exportTerrainMesh(event, 'stl'));
        listen(node('btn-dl-obj'), 'click', event => exportTerrainMesh(event, 'obj'));
        listen(node('btn-dl-atlas-pdf'), 'click', exportPdfAtlas);
        listen(node('btn-dl-vector-zip'), 'click', exportVectorBundle);
        listen(node('btn-dl-scientific-zip'), 'click', exportScientificBundle);
        listen(node('btn-dl-project-backup'), 'click', exportProjectBackup);
        listen(node('btn-import-project'), 'click', chooseProjectBackup);
        listen(node('project-backup-file'), 'change', importProjectBackup);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        operationVersion += 1;
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        closeMenu();
        resetImportControl();
      }

      function announce(kind, title, detail, recovery = '') {
        return context.announce?.(kind, title, detail, recovery);
      }

      function requireWorld(title, detail) {
        if (state.activeWorldId) return state.activeWorldId;
        announce('unavailable', title, detail);
        return null;
      }

      function toggleMenu(event) {
        event?.stopPropagation?.();
        const menu = node('export-dropdown-menu');
        const button = node('btn-export-dropdown');
        if (!menu?.classList) return;
        const opening = menu.classList.contains('hidden');
        menu.classList[opening ? 'remove' : 'add']('hidden');
        button?.setAttribute?.('aria-expanded', String(opening));
      }

      function closeMenu() {
        node('export-dropdown-menu')?.classList?.add('hidden');
        node('btn-export-dropdown')?.setAttribute?.('aria-expanded', 'false');
      }

      function exportMercator(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Mercator export needs a saved world',
          'Open or generate a committed world before exporting it.');
        if (!worldId) return;
        const selected = state.activeLayer || 'relief';
        const supported = selected === 'relief' || selected === 'biomes'
          || selected.startsWith('style_');
        if (!supported) {
          announce(
            'unavailable', 'This map cannot be exported to Mercator',
            'Mercator export is available for Relief, Biomes, and cartographic styles.',
            'Choose a supported map view, then export again.');
          return;
        }
        openExternal(
          `/api/worlds/${worldId}/export/mercator?source=${encodeURIComponent(selected)}`,
          '_blank');
      }

      function exportProjection(event, projection) {
        event?.preventDefault?.();
        const labels = {
          'equal-earth':'Equal Earth', mollweide:'Mollweide', robinson:'Robinson',
          gott:'Gott double disk',
        };
        const label = labels[projection] || 'Projection';
        const worldId = requireWorld(
          `${label} export needs a saved world`,
          'Open or generate a committed world before exporting it.');
        if (!worldId) return;
        const selected = state.activeLayer || 'relief';
        const supported = selected === 'relief' || selected === 'biomes'
          || selected.startsWith('style_');
        if (!supported) {
          announce(
            'unavailable', `This map cannot be exported to ${label}`,
            'Projection export is available for Relief, Biomes, and cartographic styles.',
            'Choose a supported map view, then export again.');
          return;
        }
        openExternal(
          `/api/worlds/${worldId}/export/projection?projection=${projection}&source=${encodeURIComponent(selected)}`,
          '_blank');
      }

      async function saveJsonResponse(response, worldId, suffix) {
        const href = urlApi.createObjectURL(await response.blob());
        const link = doc.createElement?.('a');
        if (!link) {
          urlApi.revokeObjectURL?.(href);
          return;
        }
        link.href = href;
        link.download = `${worldId}_${suffix}.json`;
        link.click?.();
        urlApi.revokeObjectURL?.(href);
      }

      function downloadMapProvenance(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Map provenance needs a saved world',
          'Open a committed world and choose a map before exporting its evidence.');
        if (!worldId) return;
        const view = (state.mapCatalog || []).find(
          row => row.id === state.activeLayer);
        const evidence = view?.contract?.evidence;
        if (!view || !evidence) {
          announce(
            'unavailable', 'Map provenance is unavailable',
            'The selected map predates the evidence contract.',
            'Reload the saved world, then choose the map again.');
          return;
        }
        const payload = {
          schema_version: 1,
          kind: 'atlas-map-provenance',
          world_id: worldId,
          map: {
            id: view.id,
            title: view.title,
            description: view.description,
            active_url: state.mapDetailActiveUrl || view.url || null,
            projection: view.projection || view.contract.projection || null,
          },
          evidence,
          source: view.contract.source,
          resolution: view.contract.resolution,
          visual_encoding: view.contract.visual_encoding,
          export_contract: view.contract.export,
        };
        if (evidence.primary_class === 'scenario') {
          const filter = state.dynamicMapFilters?.[`${worldId}:${view.id}`]
            || {};
          const parameters = Object.fromEntries(
            (view.dynamic?.parameters || []).map(parameter => {
              const value = filter.parameters?.[parameter.key]
                || parameter.default || parameter.options?.[0]?.key || '';
              const option = (parameter.options || []).find(
                row => row.key === value) || null;
              return [parameter.key, {
                value, label: option?.label || value,
                metrics: option?.metrics || [],
              }];
            }));
          payload.scenario = {
            ...(view.dynamic?.scenario_contract || {}),
            selected_parameters: parameters,
          };
        }
        const BlobConstructor = context.Blob || globalThis.Blob;
        const blob = new BlobConstructor(
          [JSON.stringify(payload, null, 2) + '\n'],
          { type: 'application/json' });
        const href = urlApi.createObjectURL(blob);
        const link = doc.createElement?.('a');
        if (!link) {
          urlApi.revokeObjectURL?.(href);
          return;
        }
        link.href = href;
        link.download = `${worldId}_${view.id}_provenance.json`;
        link.click?.();
        urlApi.revokeObjectURL?.(href);
        announce(
          'completed', 'Map provenance downloaded',
          `${view.title}: evidence class, inputs, scale, encoding, and limitations.`);
      }

      async function downloadTectonics(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Tectonic provenance needs a saved world',
          'Open or generate a committed world before downloading its report.');
        if (!worldId) return;
        const response = await request(
          `/api/worlds/${worldId}/file/tectonic_provenance.json`);
        if (!response.ok) {
          announce(
            'unavailable', 'Tectonic provenance was not recorded',
            'This world predates the tectonic provenance report.',
            'Re-simulate it once to create and save that report.');
          return;
        }
        await saveJsonResponse(response, worldId, 'tectonic_provenance');
      }

      async function downloadOrbit(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Orbital provenance needs a saved world',
          'Open or generate a committed world before downloading its report.');
        if (!worldId) return;
        const response = await request(
          `/api/worlds/${worldId}/file/orbital_forcing.json`);
        if (!response.ok) {
          announce(
            'unavailable', 'Orbital provenance was not recorded',
            'This world predates the orbital provenance report.',
            'Re-simulate it once to create and save that report.');
          return;
        }
        await saveJsonResponse(response, worldId, 'orbital_forcing');
      }

      async function downloadHealth(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Simulation health needs a saved world',
          'Open or generate a committed world before downloading its report.');
        if (!worldId) return;
        const response = await request(`/api/worlds/${worldId}/health`);
        if (!response.ok) {
          announce(
            'unavailable', 'Simulation health was not recorded',
            'A simulation health report is not available for this world.',
            'Re-simulate the world to run the current validation checks.');
          return;
        }
        await saveJsonResponse(response, worldId, 'simulation_health');
      }
      function exportSvg(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'SVG export needs a saved world',
          'Open or generate a committed world before exporting it.');
        if (worldId) openExternal(`/api/worlds/${worldId}/export/svg`, '_blank');
      }

      function exportTerrainMesh(event, kind) {
        event?.preventDefault?.();
        const worldId = requireWorld('Terrain export needs a saved world',
          'Open or generate a committed world before exporting terrain.');
        if (worldId) {
          if (kind === 'stl') openExternal(`/api/worlds/${worldId}/export/stl`, '_blank');
          else openExternal(`/api/worlds/${worldId}/export/obj`, '_blank');
        }
      }

      function exportGeoJson(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'GeoJSON export needs a saved world',
          'Open or generate a committed world before exporting it.');
        if (worldId) {
          openExternal(`/api/worlds/${worldId}/export/geojson`, '_blank');
        }
      }

      /* The plates bound as a book. A page size is part of the request, so
         the link asks rather than guessing: A4 fits a home printer, A3 is what
         a print shop quotes for a wall map. */
      function exportPdfAtlas(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'The bound atlas needs a saved world',
          'Open or generate a committed world with illustrated plates first.');
        if (worldId) {
          openExternal(`/api/worlds/${worldId}/export/atlas_pdf?page=a4`, '_blank');
        }
      }

      function exportVectorBundle(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Vector bundle export needs a saved world',
          'Open or generate a committed world before exporting its vector data.');
        if (worldId) {
          openExternal(`/api/worlds/${worldId}/export/vector_zip`, '_blank');
        }
      }

      function exportScientificBundle(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Scientific bundle export needs a saved world',
          'Open or generate a committed world before exporting its measured data.');
        if (worldId) {
          openExternal(
            `/api/worlds/${worldId}/export/scientific_zip`, '_blank');
        }
      }

      async function exportProjectBackup(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'Project backup needs a saved world',
          'Open a committed world before exporting its project backup.');
        if (worldId) {
          if (context.flushDocuments && !await context.flushDocuments()) {
            announce('unavailable', 'Map changes could not be saved',
              'The backup was not started.', 'Return to Render Studio to retry saving or export your recipe.');
            return;
          }
          openExternal(
            `/api/worlds/${worldId}/export/project_backup`, context.flushDocuments ? '_self' : '_blank');
        }
      }

      function chooseProjectBackup() {
        node('project-backup-file')?.click?.();
      }

      function resetImportControl() {
        const input = node('project-backup-file');
        const button = node('btn-import-project');
        if (input) input.value = '';
        if (button) {
          button.disabled = false;
          button.textContent = 'Import project backup';
        }
      }

      async function importProjectBackup() {
        const input = node('project-backup-file');
        const button = node('btn-import-project');
        const file = input?.files?.[0];
        if (!file) return;
        const version = ++operationVersion;
        if (button) {
          button.disabled = true;
          button.textContent = 'Importing project…';
        }
        try {
          const response = await request('/api/project-backup/import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/zip' },
            body: file,
          });
          const result = await response.json();
          if (version !== operationVersion || !initialized) return;
          if (!response.ok) {
            throw new Error(result.error || 'Project import failed');
          }
          await context.loadArchive?.();
          if (version !== operationVersion || !initialized) return;
          await context.loadWorld?.(result.world_id);
        } catch (error) {
          if (version !== operationVersion || !initialized) return;
          announce(
            'failed', 'Project backup was not imported', error.message,
            'No existing world was changed. Check the backup file and try again.');
        } finally {
          if (version !== operationVersion || !initialized) return;
          resetImportControl();
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        toggleMenu,
        closeMenu,
        exportMercator,
        exportProjection,
        downloadTectonics,
        downloadOrbit,
        downloadHealth,
        downloadMapProvenance,
        exportSvg,
        exportGeoJson,
        exportPdfAtlas,
        exportVectorBundle,
        exportScientificBundle,
        exportProjectBackup,
        chooseProjectBackup,
        importProjectBackup,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

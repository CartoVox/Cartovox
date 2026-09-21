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
      const formatBytes = context.formatBytes || (bytes => {
        const value = Number(bytes || 0);
        if (value >= 1e9) return `${(value / 1e9).toFixed(1)} GB`;
        if (value >= 1e6) return `${(value / 1e6).toFixed(1)} MB`;
        if (value >= 1e3) return `${Math.round(value / 1e3)} KB`;
        return `${value} bytes`;
      });
      const setIntervalFn = context.setInterval || setInterval;
      const clearIntervalFn = context.clearInterval || clearInterval;
      const now = context.now || (() => Date.now());
      const listeners = [];
      let initialized = false;
      let operationVersion = 0;
      let pdfPlanVersion = 0;
      let pdfExportVersion = 0;
      let pdfTimer = null;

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
        listen(node('btn-dl-atlas-pdf-quick'), 'click', exportPdfAtlasQuick);
        listen(node('btn-dl-atlas-pdf'), 'click', exportPdfAtlas);
        listen(node('atlas-pdf-page'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-labels'), 'change', loadPdfPlan);
        listen(node('btn-atlas-pdf-export'), 'click', startConfiguredPdf);
        listen(node('btn-atlas-pdf-close'), 'click', closePdfSetup);
        listen(node('btn-atlas-pdf-cancel'), 'click', closePdfSetup);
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
        pdfPlanVersion += 1;
        pdfExportVersion += 1;
        clearPdfTimer();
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

      function pdfOptions() {
        return {
          page: node('atlas-pdf-page')?.value || 'a4',
          labelled: node('atlas-pdf-labels')?.value !== 'unlabelled',
        };
      }

      function showPdfSetup(worldId) {
        const modal = node('atlas-pdf-modal');
        if (!modal) return;
        modal.dataset.worldId = worldId;
        modal.dataset.interactionState = 'idle';
        modal.classList.remove('hidden');
        closeMenu();
      }

      function closePdfSetup() {
        node('atlas-pdf-modal')?.classList?.add('hidden');
      }

      function setPdfStatus(message, error = false) {
        const status = node('atlas-pdf-status');
        if (!status) return;
        status.textContent = message || '';
        status.classList?.toggle('is-error', Boolean(error));
      }

      function clearPdfTimer() {
        if (pdfTimer !== null) clearIntervalFn(pdfTimer);
        pdfTimer = null;
      }

      function renderPdfPlan(plan) {
        const pageName = String(plan.page || '').toUpperCase();
        const dimensions = Array.isArray(plan.page_mm)
          ? ` · ${plan.page_mm.join(' × ')} mm` : '';
        const title = node('atlas-pdf-plan-title');
        if (title) title.textContent = plan.ready
          ? `${plan.world} · ${pageName}${dimensions}`
          : `${plan.world || 'This world'} has no illustrated plates to bind`;
        const summary = node('atlas-pdf-plan-summary');
        if (summary) summary.textContent = plan.ready
          ? `${plan.pages} pages: ${plan.plates} map plate${plan.plates === 1 ? '' : 's'}, title, contents, and production notes.`
          : 'Create the illustrated atlas first, then return here to bind it.';
        const counts = plan.counts || {};
        const sheets = node('atlas-pdf-plan-sheets');
        if (sheets) sheets.textContent = plan.ready
          ? `${Number(counts.world || 0)} world · ${Number(counts.continent || 0)} continent · ${Number(counts.region || 0)} regional · ${plan.labelled ? 'named' : 'without labels'}`
          : 'None';
        const size = node('atlas-pdf-plan-size');
        if (size) size.textContent = plan.ready
          ? `About ${formatBytes(plan.estimated_bytes)}` : 'No file yet';
        const density = plan.density || {};
        const densityNode = node('atlas-pdf-plan-density');
        if (densityNode) {
          densityNode.textContent = plan.ready
            ? density.minimum_dpi
              ? `Lowest plate ${density.minimum_dpi} DPI; highest ${density.maximum_dpi} DPI`
                + (density.reduced_plates
                  ? `; ${density.reduced_plates} capped at ${density.ceiling_dpi} DPI`
                  : '; saved pixels remain native')
              : 'Density could not be read from the saved plates'
            : '—';
        }
        const limitations = node('atlas-pdf-limitations');
        if (limitations) limitations.textContent = (plan.limitations || []).join(' ');
        const button = node('btn-atlas-pdf-export');
        if (button) button.disabled = !plan.ready;
      }

      async function loadPdfPlan() {
        const modal = node('atlas-pdf-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        if (!worldId) return null;
        const version = ++pdfPlanVersion;
        const { page, labelled } = pdfOptions();
        if (modal) modal.dataset.interactionState = 'loading';
        const button = node('btn-atlas-pdf-export');
        if (button) button.disabled = true;
        setPdfStatus('Reading the saved plates…');
        try {
          const response = await request(
            `/api/worlds/${worldId}/export/atlas_pdf/plan?page=${encodeURIComponent(page)}`
              + `&labels=${labelled ? 'named' : 'unlabelled'}`);
          const plan = await response.json();
          if (!initialized || version !== pdfPlanVersion) return null;
          if (!response.ok) throw new Error(plan.error || 'The PDF plan could not be read');
          renderPdfPlan(plan);
          modal.dataset.interactionState = plan.ready ? 'ready' : 'unavailable';
          setPdfStatus(plan.ready
            ? 'Review the contents and print limits, then download.'
            : 'No PDF will be created until illustrated plates exist.');
          return plan;
        } catch (error) {
          if (!initialized || version !== pdfPlanVersion) return null;
          modal.dataset.interactionState = 'failed';
          setPdfStatus(error.message || 'The PDF plan could not be read.', true);
          return null;
        }
      }

      /* The reviewed route: plan first, then one explicit download. */
      async function exportPdfAtlas(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'The bound atlas needs a saved world',
          'Open or generate a committed world with illustrated plates first.');
        if (!worldId) return false;
        showPdfSetup(worldId);
        return loadPdfPlan();
      }

      /* The no-setup route retains the prior one-click A4/named behaviour,
         but it now owns visible progress and a real download completion. */
      async function exportPdfAtlasQuick(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          'The bound atlas needs a saved world',
          'Open or generate a committed world with illustrated plates first.');
        if (!worldId) return false;
        const page = node('atlas-pdf-page');
        const labels = node('atlas-pdf-labels');
        if (page) page.value = 'a4';
        if (labels) labels.value = 'named';
        showPdfSetup(worldId);
        const plan = await loadPdfPlan();
        if (!plan?.ready) return false;
        return startPdfDownload(worldId, { page: 'a4', labelled: true });
      }

      async function startConfiguredPdf(event) {
        event?.preventDefault?.();
        const modal = node('atlas-pdf-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        if (!worldId) return false;
        return startPdfDownload(worldId, pdfOptions());
      }

      async function startPdfDownload(worldId, options) {
        const version = ++pdfExportVersion;
        const modal = node('atlas-pdf-modal');
        const button = node('btn-atlas-pdf-export');
        const page = String(options.page || 'a4');
        const labels = options.labelled ? 'named' : 'unlabelled';
        if (modal) modal.dataset.interactionState = 'loading';
        if (button) {
          button.disabled = true;
          button.textContent = 'Building PDF…';
        }
        const started = now();
        const updateElapsed = () => {
          const elapsed = Math.max(0, Math.floor((now() - started) / 1000));
          setPdfStatus(`Binding the saved plates… ${elapsed}s elapsed. You can close this dialog; the download will still finish.`);
        };
        clearPdfTimer();
        updateElapsed();
        pdfTimer = setIntervalFn(updateElapsed, 1000);
        announce('progress', 'Binding the atlas',
          `${page.toUpperCase()} · ${options.labelled ? 'named plates' : 'plates without labels'}`,
          'The download starts when the PDF is complete.');
        try {
          const response = await request(
            `/api/worlds/${worldId}/export/atlas_pdf?page=${encodeURIComponent(page)}`
              + `&labels=${labels}`);
          if (!response.ok) {
            let message = 'The PDF could not be created';
            try { message = (await response.json()).error || message; } catch (_) {}
            throw new Error(message);
          }
          const blob = await response.blob();
          if (!initialized || version !== pdfExportVersion) return false;
          const href = urlApi.createObjectURL(blob);
          const link = doc.createElement?.('a');
          if (!link) throw new Error('The browser could not create the download');
          link.href = href;
          link.download = `${worldId}_atlas_${page}${options.labelled ? '' : '-unlabelled'}.pdf`;
          link.click?.();
          urlApi.revokeObjectURL?.(href);
          if (modal) modal.dataset.interactionState = 'completed';
          setPdfStatus(`Downloaded ${link.download} · ${formatBytes(blob.size)}.`);
          announce('completed', 'Atlas PDF downloaded',
            `${page.toUpperCase()} · ${options.labelled ? 'named plates' : 'plates without labels'} · ${formatBytes(blob.size)}.`);
          return true;
        } catch (error) {
          if (!initialized || version !== pdfExportVersion) return false;
          if (modal) modal.dataset.interactionState = 'failed';
          setPdfStatus(error.message || 'The PDF could not be created.', true);
          announce('failed', 'Atlas PDF was not created',
            error.message || 'The export failed.',
            'The saved plates were not changed. Review the plan and try again.');
          return false;
        } finally {
          if (version === pdfExportVersion) {
            clearPdfTimer();
            if (button) {
              button.disabled = false;
              button.textContent = 'Download PDF';
            }
          }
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
        exportPdfAtlasQuick,
        loadPdfPlan,
        startConfiguredPdf,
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

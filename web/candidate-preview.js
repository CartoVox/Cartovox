/* CartoVox approximate candidate preview lifecycle. */
(function attachAtlasCandidatePreview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidatePreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidatePreviewModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const ImageConstructor = context.Image;
      const setWorldUIState = context.setWorldUIState || (() => {});
      const resetTravelLab = context.resetTravelLab || (() => {});
      const clearMapCatalog = context.clearMapCatalog || (() => {});
      const closeLoreFeature = context.closeLoreFeature || (() => {});
      const renderWorldDashboard = context.renderWorldDashboard || (() => {});
      const renderStatsStrip = context.renderStatsStrip || (() => {});
      const renderActiveCodexView = context.renderActiveCodexView || (() => {});
      // The build's structural inputs (AtlasCreateWorkflow.generationInputs),
      // so the preview of a seed is the world that seed builds.
      const generationInputs = context.generationInputs || (() => ({}));
      const inputSignature = context.inputSignature || (() => '');
      const generationAction = context.generationAction
        || (() => ({ label: 'Generate this world' }));
      const syncPresetUI = context.syncPresetUI || (() => {});
      const saveWorkspace = context.saveWorkspace || (() => {});
      const switchTab = context.switchTab || (() => {});
      const announce = context.announce || (() => {});
      const logError = context.logError || (() => {});
      // Choose shows the seed it last previewed, map and fit, in place.
      const onPreview = context.onPreview || (() => {});
      let initialized = false;
      let previewVersion = 0;
      let requestedPreview = null;
      let requestedTier = null;
      let waitingForWorld = null;
      const tierListeners = [];
      function selectedTier() {
        const value = doc.querySelector?.('input[name="header-tier"]:checked')?.value;
        return ['sketch', 'quick', 'full'].includes(value) ? value : null;
      }

      function previewNode(id) {
        return doc.getElementById?.(id) || null;
      }

      function setBusy(busy) {
        elements.mapLoadingState?.classList?.toggle('hidden', !busy);
        previewNode('map-viewport')?.setAttribute?.(
          'aria-busy', String(Boolean(busy)));
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        const refresh = () => Promise.resolve().then(() => {
          if (!initialized || !requestedPreview || state.activeWorldId
              || requestedTier === selectedTier()) return;
          // Back on Create, the Build step draws its own previews. Don't
          // also simulate every intermediate tier for the hidden World tab.
          const world = previewNode('tab-studio');
          if (world && win.IntersectionObserver && !world.classList.contains('active')) {
            if (!waitingForWorld) {
              waitingForWorld = new win.IntersectionObserver(entries => {
                if (!entries.some(entry => entry.isIntersecting)) return;
                waitingForWorld?.disconnect();
                waitingForWorld = null;
                refresh();
              });
              waitingForWorld.observe(world);
            }
            return;
          }
          preview(...requestedPreview);
        });
        const controls = [...(doc.querySelectorAll?.('input[name="header-tier"]') || []),
          previewNode('header-memory-profile'), previewNode('header-atlas')];
        for (const control of controls) {
          control?.addEventListener?.('change', refresh);
          if (control) tierListeners.push([control, refresh]);
        }
        return controller;
      }

      function cancel(options = {}) {
        waitingForWorld?.disconnect();
        waitingForWorld = null;
        requestedPreview = null;
        previewVersion += 1;
        setBusy(false);
        if (options.hide) {
          previewNode('candidate-preview-context')?.classList?.add('hidden');
        }
        return previewVersion;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        tierListeners.splice(0).forEach(([radio, handler]) => radio.removeEventListener?.('change', handler));
        requestedPreview = null;
        cancel({ hide: true });
      }

      function isCurrent(version) {
        return initialized && version === previewVersion;
      }

      function inspect(seed) {
        const numericSeed = Number(seed);
        if (!Number.isFinite(numericSeed)) return null;
        const candidate = [...(state.candidateWorlds || []), ...(state.candidateVariations || [])]
          .find(item => Number(item.choice_id ?? item.seed) === numericSeed);
        if (candidate) {
          state.candidateSelected = Number(candidate.choice_id ?? candidate.seed);
          state.createSeedShortcut = false;
        }
        const preset = candidate?.preset || state.activePreset;
        state.activeSeed = Number(candidate?.seed ?? numericSeed);
        if (elements.headerSeedInput) {
          elements.headerSeedInput.value = String(candidate?.seed ?? numericSeed);
        }
        syncPresetUI(preset);
        if (candidate) saveWorkspace();
        const result = preview(Number(candidate?.seed ?? numericSeed), preset, numericSeed);
        switchTab('studio');
        return result;
      }

      async function decodeThumbnail(dataUrl) {
        await new Promise((resolve, reject) => {
          const preload = new ImageConstructor();
          preload.onload = resolve;
          preload.onerror = () => reject(
            new Error(t('The preview map image could not be decoded.')));
          preload.src = dataUrl;
        });
      }

      async function preview(seed, preset, choiceId = state.candidateSelected) {
        const subject = [...(state.candidateWorlds || []), ...(state.candidateVariations || [])]
          .find(item => Number(item.choice_id ?? item.seed) === Number(choiceId));
        const matchingChoice = !state.createSeedShortcut && subject
          && Number(subject.seed) === Number(seed) ? choiceId : null;
        if (!initialized) return null;
        requestedPreview = [seed, preset, choiceId];
        const tier = selectedTier();
        requestedTier = tier;
        const version = ++previewVersion;
        setBusy(true);
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent =
            t('Preview only · cell inspection requires a generated world');
        }

        try {
          // Take the inputs from Create while its authored sheet is still open.
          // Preparing World can yield and switch the controls to their map state.
          const body = JSON.stringify({
            seed, preset, width: 720, height: 360,
            ...(tier ? { tier } : {}),
            ...generationInputs({ candidate: matchingChoice }),
          });
          const signature = inputSignature();
          if (context.prepareWorld) {
            await context.prepareWorld();
            if (!isCurrent(version)) return null;
          }
          if (state.activeWorldId) {
            state.previewReturnWorldId = state.activeWorldId;
          }
          state.activeWorldId = null;
          // A temporary map must never expose the previous saved world's
          // inspectable data while its own request is still in flight.
          state.activeWorldData = null;
          setWorldUIState('preview');
          resetTravelLab();
          clearMapCatalog('Fast preview');
          win.mapEditor?.activateWorld?.(null);
          closeLoreFeature();
          elements.cellInspector?.classList?.add('hidden');
          elements.regionExplorer?.classList?.add('hidden');
          elements.loreOverlayPanel?.classList?.add('hidden');
          previewNode('climate-lab-panel')?.classList?.add('hidden');
          previewNode('weather-year-panel')?.classList?.add('hidden');
          previewNode('director-audit-panel')?.classList?.add('hidden');
          previewNode('erosion-lab-panel')?.classList?.add('hidden');
          previewNode('coast-lab-panel')?.classList?.add('hidden');
          previewNode('cataclysm-lab-panel')?.classList?.add('hidden');
          if (elements.activeWorldTitle) {
            elements.activeWorldTitle.textContent = t('World #{seed}', { seed });
          }
          if (elements.activeWorldBadge) {
            elements.activeWorldBadge.hidden = false;
            elements.activeWorldBadge.textContent = t('Approximate Preview');
            elements.activeWorldBadge.style.color = 'var(--accent)';
          }
          renderWorldDashboard({
            name: `Candidate #${seed}`, seed, preset,
            summary: null, manifest: null, preview: {},
          });

          const previewContext = previewNode('candidate-preview-context');
          const previewTitle = previewNode('candidate-preview-title');
          const previewStatus = previewNode('candidate-preview-status');
          const previewGenerate = previewNode('candidate-preview-generate');
          if (previewTitle) {
            previewTitle.textContent = t('Candidate #{seed} · not saved', { seed });
          }
          if (previewStatus) {
            previewStatus.textContent = t('Building an approximate map. World editing and saved-world tools remain unavailable.');
          }
          if (previewGenerate) {
            previewGenerate.dataset.seed = String(seed);
            previewGenerate.dataset.preset = String(preset);
            previewGenerate.textContent = generationAction().label;
          }
          previewContext?.classList?.remove('hidden');

          const response = await request('/api/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body,
          });
          if (!isCurrent(version)) return null;
          const data = await response.json();
          if (!isCurrent(version)) return null;
          if (!response.ok) {
            throw new Error(
              data.error || t('The preview service could not build this candidate.'));
          }
          if (typeof data.thumbnail !== 'string'
              || !data.thumbnail.startsWith('data:image/')) {
            throw new Error(
              t('The preview completed without a usable map image.'));
          }

          // Decode off-screen first. A malformed or truncated data URL must
          // become a visible error, never a blank apparently-successful map.
          await decodeThumbnail(data.thumbnail);
          if (!isCurrent(version)) return null;
          state.activeWorldData = data;
          state.lastPreview = { seed: Number(seed), preset: String(preset),
            inputSignature: signature, data };
          onPreview(state.lastPreview);
          if (elements.activeMapImg) elements.activeMapImg.src = data.thumbnail;
          win.planetGlobe?.updateTexture?.(data.thumbnail);
          if (previewStatus) {
            previewStatus.textContent = t('Approximate preview ready. Generate this world to unlock editing, diagnostics and saved-world tools.')
              + (data.placed_regions || []).map(region => Number(region.land_cells) === 0
                ? ` ${t('{name} has no land here; move it in Describe.', { name: region.name || t('An authored area') })}`
                : '').join('');
          }
          renderStatsStrip(data.stats || {});
          renderWorldDashboard({
            name: `Candidate #${seed}`, seed, preset,
            summary: null, manifest: null, preview: data,
          });
          renderActiveCodexView();
          return data;
        } catch (error) {
          if (!isCurrent(version)) return null;
          logError('Failed to preview seed:', error);
          const previewStatus = previewNode('candidate-preview-status');
          if (previewStatus) {
            previewStatus.textContent = t('Preview failed: {error}', { error: error.message });
          }
          if (elements.mapMouseCoords) {
            elements.mapMouseCoords.textContent =
              t('Preview failed: {error}', { error: error.message });
          }
          announce(
            'failed',
            'Candidate preview could not be built',
            error.message,
            'The candidate remains in your shortlist. Return there to retry '
              + 'or inspect another candidate.',
          );
          return null;
        } finally {
          if (isCurrent(version)) setBusy(false);
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        cancel,
        inspect,
        preview,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

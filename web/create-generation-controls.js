/* Atlas Studio Create action policy, persisted options, and static controls. */
(function attachAtlasCreateGenerationControls(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateGenerationControls = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createGenerationControlsModule() {
    'use strict';

    const CREATE_GENERATION_OPTIONS_KEY = 'atlasStudio.generationOptions';
    const QUALITY_VALUES = Object.freeze(['draft', 'publication']);
    const LABEL_OUTPUT_VALUES = Object.freeze(['named', 'unlabelled', 'both']);
    const LABEL_PROFILE_VALUES = Object.freeze(['quiet', 'balanced', 'reference']);
    const LAKE_PROFILE_VALUES = Object.freeze(['scientific', 'balanced', 'major']);

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      const workflow = context.workflow;
      const interactionState = context.interactionState;
      const request = context.fetch;
      const previewSeed = context.previewSeed || (() => {});
      const switchTab = context.switchTab || (() => {});
      const rollBatch = context.rollBatch || (() => {});
      const triggerFullGeneration = context.triggerFullGeneration || (() => {});
      const openExternal = context.openExternal || (() => {});
      let initialized = false;
      let restored = false;
      let cancelVersion = 0;
      const listeners = [];

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function actionModel() {
        const atlas = Boolean(node('header-atlas')?.checked);
        const quick = Boolean(node('header-quick')?.checked);
        return workflow?.actionModel?.({ atlas, quick }) || {
          id: atlas ? 'publication-atlas' : quick ? 'quick-world' : 'full-world',
          label: atlas ? 'Generate publication atlas'
            : quick ? 'Create Quick world' : 'Create full-resolution world',
          settingsLabel: atlas ? 'Generate publication atlas with these'
            : quick ? 'Create Quick world with these'
              : 'Create full-resolution world with these',
          note: '',
        };
      }

      function seedValue() {
        return workflow?.seedValue?.(elements.headerSeedInput?.value ?? '')
          ?? null;
      }

      function renderContract() {
        const host = node('create-contract-inputs');
        if (!host) return '';
        const selection = elements.headerPresetSelect?.selectedOptions?.[0]
          ?.textContent?.trim() || state.activePreset || 'World shape';
        const seed = seedValue();
        const thesis = node('brief-thesis')?.value?.trim() || '';
        const must = (node('brief-must-have')?.value || '')
          .split(',').map(value => value.trim()).filter(Boolean).length;
        const avoid = (node('brief-avoid')?.value || '')
          .split(',').map(value => value.trim()).filter(Boolean).length;
        const overrides = Object.entries(state.settingsValues || {}).filter(
          ([name, value]) => state.settingsBaseline?.[name] !== undefined
            && String(value) !== String(state.settingsBaseline[name])).length;
        const parts = [selection];
        if (seed === null) {
          parts.push('Enter a whole-number seed from 0 to 2,147,483,647');
        } else {
          parts.push(`seed ${seed}`);
        }
        if (!thesis) parts.push('brief ready for a thesis');
        else if (state.briefSaveFailed) {
          parts.push('brief changed · local autosave unavailable');
        } else {
          parts.push('brief autosaved');
        }
        if (must || avoid) {
          parts.push(`${must} must-have${must === 1 ? '' : 's'} · ${avoid} avoid`);
        }
        if (overrides) {
          parts.push(`${overrides} advanced change${
            overrides === 1 ? '' : 's'} autosaved`);
        }
        host.textContent = parts.join(' · ');
        host.classList?.toggle('is-invalid', seed === null);
        elements.headerSeedInput?.setAttribute?.(
          'aria-invalid', String(seed === null));
        return host.textContent;
      }

      function syncAction() {
        const model = actionModel();
        if (elements.btnGenerateFull) {
          elements.btnGenerateFull.textContent = model.label;
          elements.btnGenerateFull.dataset.workflow = model.id;
        }
        const settingsButton = node('btn-settings-generate');
        if (settingsButton) settingsButton.textContent = model.settingsLabel;
        const note = node('create-primary-note');
        if (note) note.textContent = model.note;
        const consequenceText = model.consequence
          || 'Saved world with reproducible simulation data';
        const consequence = node('create-generate-consequence');
        if (consequence) consequence.textContent = consequenceText;
        const output = node('create-output-summary');
        if (output) output.textContent = consequenceText;
        doc.querySelectorAll?.('.candidate-generate, #candidate-preview-generate')
          ?.forEach(button => { button.textContent = model.label; });
        renderContract();
        return model;
      }

      function focusInvalidSeed() {
        renderContract();
        elements.headerSeedInput?.focus?.();
      }

      function atlasOptions() {
        return {
          quality: node('header-atlas-quality')?.value || 'publication',
          include_world: Boolean(node('header-atlas-world')?.checked),
          include_continents: Boolean(node('header-atlas-continents')?.checked),
          include_regions: Boolean(node('header-atlas-regions')?.checked),
          label_output: node('header-atlas-label-output')?.value || 'both',
          label_profile: node('header-atlas-label-profile')?.value || 'balanced',
          lake_profile: node('header-lake-display-profile')?.value || 'balanced',
          projection: node('header-map-projection')?.value || 'equal-earth',
        };
      }

      function savePreferences() {
        const quick = node('header-quick');
        const atlas = node('header-atlas');
        try {
          storage.setItem(CREATE_GENERATION_OPTIONS_KEY, JSON.stringify({
            quick: Boolean(quick?.checked),
            atlas: atlas ? Boolean(atlas.checked) : true,
            atlasQuality: node('header-atlas-quality')?.value || 'publication',
            atlasLabelOutput: node('header-atlas-label-output')?.value || 'both',
            atlasLabelProfile: node('header-atlas-label-profile')?.value
              || 'balanced',
            lakeDisplayProfile: node('header-lake-display-profile')?.value
              || 'balanced',
            mapProjection: node('header-map-projection')?.value || 'equal-earth',
            atlasWorld: Boolean(node('header-atlas-world')?.checked),
            atlasContinents: Boolean(node('header-atlas-continents')?.checked),
            atlasRegions: Boolean(node('header-atlas-regions')?.checked),
          }));
          return true;
        } catch (_) {
          return false;
        }
      }

      function syncAtlasOptions() {
        const atlasEnabled = Boolean(node('header-atlas')?.checked);
        const labelOutput = node('header-atlas-label-output');
        const labelDetail = node('header-atlas-label-detail');
        const labelProfile = node('header-atlas-label-profile');
        node('header-atlas-options')?.classList?.toggle(
          'is-disabled', !atlasEnabled);
        if (labelDetail) {
          labelDetail.hidden = !atlasEnabled
            || labelOutput?.value === 'unlabelled';
        }
        if (labelProfile) {
          labelProfile.disabled = !atlasEnabled
            || labelOutput?.value === 'unlabelled';
        }
        savePreferences();
        syncAction();
      }

      function restorePreferences() {
        const quick = node('header-quick');
        const atlas = node('header-atlas');
        try {
          const saved = JSON.parse(
            storage.getItem(CREATE_GENERATION_OPTIONS_KEY) || '{}');
          if (quick && typeof saved.quick === 'boolean') quick.checked = saved.quick;
          if (atlas && typeof saved.atlas === 'boolean') atlas.checked = saved.atlas;
          const quality = node('header-atlas-quality');
          if (quality && QUALITY_VALUES.includes(saved.atlasQuality)) {
            quality.value = saved.atlasQuality;
          }
          const labelOutput = node('header-atlas-label-output');
          if (labelOutput && LABEL_OUTPUT_VALUES.includes(saved.atlasLabelOutput)) {
            labelOutput.value = saved.atlasLabelOutput;
          }
          const labelProfile = node('header-atlas-label-profile');
          if (labelProfile) {
            if (LABEL_PROFILE_VALUES.includes(saved.atlasLabelProfile)) {
              labelProfile.value = saved.atlasLabelProfile;
            } else if (saved.atlasVillageDensity !== undefined) {
              const density = Number(saved.atlasVillageDensity);
              labelProfile.value = density <= 0.3 ? 'quiet'
                : density >= 0.8 ? 'reference' : 'balanced';
            }
          }
          const lakeProfile = node('header-lake-display-profile');
          if (lakeProfile && LAKE_PROFILE_VALUES.includes(
            saved.lakeDisplayProfile)) {
            lakeProfile.value = saved.lakeDisplayProfile;
          }
          const projection = node('header-map-projection');
          if (projection && ['equirectangular', 'equal-earth', 'robinson', 'mollweide',
            'mercator', 'gott']
            .includes(saved.mapProjection)) {
            projection.value = saved.mapProjection;
          }
          for (const [id, key] of [
            ['header-atlas-world', 'atlasWorld'],
            ['header-atlas-continents', 'atlasContinents'],
            ['header-atlas-regions', 'atlasRegions'],
          ]) {
            const input = node(id);
            if (input && typeof saved[key] === 'boolean') {
              input.checked = saved[key];
            }
          }
        } catch (_) {
          try {
            storage.removeItem(CREATE_GENERATION_OPTIONS_KEY);
          } catch (_) { /* unavailable */ }
        }
        restored = true;
        syncAtlasOptions();
        return atlasOptions();
      }

      /* Output choices carried by a world recipe. Unknown values are left
         as they are rather than guessed. */
      function applyOptions(options = {}) {
        const assign = (id, property, value) => {
          const control = node(id);
          if (control && value !== undefined) control[property] = value;
        };
        if (typeof options.quick === 'boolean') assign('header-quick', 'checked', options.quick);
        if (typeof options.atlas === 'boolean') assign('header-atlas', 'checked', options.atlas);
        const atlas = options.atlas_options && typeof options.atlas_options === 'object'
          ? options.atlas_options : {};
        if (QUALITY_VALUES.includes(atlas.quality)) {
          assign('header-atlas-quality', 'value', atlas.quality);
        }
        if (LABEL_OUTPUT_VALUES.includes(atlas.label_output)) {
          assign('header-atlas-label-output', 'value', atlas.label_output);
        }
        if (LABEL_PROFILE_VALUES.includes(atlas.label_profile)) {
          assign('header-atlas-label-profile', 'value', atlas.label_profile);
        }
        if (LAKE_PROFILE_VALUES.includes(atlas.lake_profile)) {
          assign('header-lake-display-profile', 'value', atlas.lake_profile);
        }
        for (const [id, key] of [
          ['header-atlas-world', 'include_world'],
          ['header-atlas-continents', 'include_continents'],
          ['header-atlas-regions', 'include_regions'],
        ]) {
          if (typeof atlas[key] === 'boolean') assign(id, 'checked', atlas[key]);
        }
        syncAtlasOptions();
        return atlasOptions();
      }

      function resetPreferences() {
        const assign = (id, property, value) => {
          const control = node(id);
          if (control) control[property] = value;
        };
        assign('header-quick', 'checked', false);
        assign('header-atlas', 'checked', true);
        assign('header-atlas-quality', 'value', 'publication');
        assign('header-atlas-label-output', 'value', 'both');
        assign('header-atlas-label-profile', 'value', 'balanced');
        assign('header-lake-display-profile', 'value', 'balanced');
        assign('header-map-projection', 'value', 'equal-earth');
        assign('header-atlas-world', 'checked', true);
        assign('header-atlas-continents', 'checked', true);
        assign('header-atlas-regions', 'checked', true);
        syncAtlasOptions();
        return atlasOptions();
      }

      async function cancelGeneration() {
        if (!state.activeJobId) return false;
        const version = ++cancelVersion;
        interactionState?.setDisabled?.(
          elements.btnCancelGeneration, true,
          'The cancellation request is already being sent.');
        const atlasOnly = state.generationAtlasPhase;
        if (elements.generationStepText) {
          elements.generationStepText.textContent = atlasOnly
            ? 'Finishing the current plate; remaining sheets will be deferred…'
            : 'Cancellation requested; finishing the current safe unit…';
        }
        try {
          const response = await request('/api/generate/cancel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              world_id: state.activeJobId,
              mode: atlasOnly ? 'atlas' : 'run',
            }),
          });
          const result = await response.json();
          if (!initialized || version !== cancelVersion) return false;
          if (!response.ok) {
            throw new Error(result.error || 'cancel request failed');
          }
          return true;
        } catch (error) {
          if (!initialized || version !== cancelVersion) return false;
          if (elements.generationStepText) {
            elements.generationStepText.textContent =
              `Could not cancel: ${error.message}`;
          }
          return false;
        } finally {
          if (initialized && version === cancelVersion) {
            interactionState?.setDisabled?.(
              elements.btnCancelGeneration, false);
          }
        }
      }

      function installListeners() {
        listen(node('header-quick'), 'change', () => {
          savePreferences();
          syncAction();
        });
        listen(node('header-atlas'), 'change', syncAtlasOptions);
        listen(node('header-atlas-label-output'), 'change', syncAtlasOptions);
        doc.querySelectorAll?.(
          '#header-map-options select, #header-atlas-options input, '
            + '#header-atlas-options select')?.forEach(control =>
          listen(control, 'change', savePreferences));

        listen(elements.btnQuickPreview, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          state.activeSeed = seed;
          state.activePreset = elements.headerPresetSelect?.value;
          previewSeed(state.activeSeed, state.activePreset);
          switchTab('studio');
        });
        listen(elements.btnGenerateFull, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          triggerFullGeneration(seed, elements.headerPresetSelect?.value);
        });
        listen(elements.btnRollBatch, 'click', () => rollBatch(6));
        listen(elements.btnRollSimilar, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          rollBatch(24, seed);
        });
        listen(elements.headerSeedInput, 'input', renderContract);
        listen(elements.btnCloseModal, 'click', () => {
          elements.generationModal?.classList?.add('hidden');
        });
        listen(elements.btnCancelGeneration, 'click', cancelGeneration);
        listen(elements.btnViewGeneratedWorld, 'click', async () => {
          const worldId = elements.generationModal?.dataset?.jobWorldId;
          const destination = elements.generationModal?.dataset?.jobDestination;
          if (worldId && state.activeWorldId !== worldId) {
            await context.openWorld?.(worldId);
          }
          elements.generationModal?.classList?.add('hidden');
          switchTab(destination === 'atlas' ? 'atlas' : 'studio');
        });
        listen(elements.btnExportMarkdown, 'click', () => {
          if (!state.activeWorldId) return;
          openExternal(
            `/api/worlds/${state.activeWorldId}/file/WORLDBOOK.md`, '_blank');
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        if (!restored) restorePreferences();
        installListeners();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        cancelVersion += 1;
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      const controller = Object.freeze({
        init,
        dispose,
        actionModel,
        syncAction,
        seedValue,
        renderContract,
        focusInvalidSeed,
        savePreferences,
        restorePreferences,
        resetPreferences,
        applyOptions,
        atlasOptions,
        cancelGeneration,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return { STORAGE_KEY: CREATE_GENERATION_OPTIONS_KEY, create };
  }));

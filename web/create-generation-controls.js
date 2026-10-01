/* CartoVox Create action policy, persisted options, and static controls. */
(function attachAtlasCreateGenerationControls(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateGenerationControls = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createGenerationControlsModule() {
    'use strict';

    const CREATE_GENERATION_OPTIONS_KEY = 'cartovox.generationOptions';
    const QUALITY_VALUES = Object.freeze(['draft', 'publication']);
    const TIER_VALUES = Object.freeze(['sketch', 'quick', 'full']);
    const LABEL_OUTPUT_VALUES = Object.freeze(['named', 'unlabelled', 'both']);
    const LABEL_PROFILE_VALUES = Object.freeze(['quiet', 'balanced', 'reference']);
    const LAKE_PROFILE_VALUES = Object.freeze(['scientific', 'balanced', 'major']);
    /* The Atlas Edition: a paper to bind the plates into once they are
       drawn (world/atlas_edition.py), or none. */
    const EDITION_VALUES = Object.freeze(['none', 'a4', 'a3', 'letter']);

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

      /* The three tier radios share a name, so they are read and written as
         one value rather than three independent controls. */
      function tierValue() {
        const chosen = doc.querySelector?.(
          'input[name="header-tier"]:checked');
        const value = chosen?.value;
        return TIER_VALUES.includes(value) ? value : 'full';
      }

      function setTier(value) {
        if (!TIER_VALUES.includes(value)) return;
        (doc.querySelectorAll?.('input[name="header-tier"]') || []).forEach(
          radio => { radio.checked = radio.value === value; });
      }

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function editionValue() {
        const value = node('header-atlas-edition')?.value;
        return EDITION_VALUES.includes(value) ? value : 'none';
      }

      function actionModel() {
        const atlas = Boolean(node('header-atlas')?.checked);
        const tier = tierValue();
        const edition = editionValue();
        return workflow?.actionModel?.({ atlas, tier, edition }) || {
          id: atlas ? 'publication-atlas' : `${tier}-world`,
          label: atlas ? 'Generate publication atlas'
            : tier === 'sketch' ? 'Create Sketch world'
              : tier === 'quick' ? 'Create Quick world'
                : 'Create full-resolution world',
          settingsLabel: atlas ? 'Generate publication atlas with these'
            : tier === 'sketch' ? 'Create Sketch world with these'
              : tier === 'quick' ? 'Create Quick world with these'
                : 'Create full-resolution world with these',
          note: '',
        };
      }

      function seedValue() {
        return workflow?.seedValue?.(elements.headerSeedInput?.value ?? '')
          ?? null;
      }

      function briefSignature() {
        const brief = state.activeBrief || {
          thesis: node('brief-thesis')?.value || '',
          must_have: node('brief-must-have')?.value || '',
          avoid: node('brief-avoid')?.value || '',
        };
        try {
          return JSON.stringify(brief);
        } catch (_error) {
          return '';
        }
      }

      /* The map an author imported or drew, as Create has to describe it: it
         outlives the run it was brought in for, and every later world built
         from this sheet stands on its coastline until it is removed. */
      function foundationMapModel() {
        const upload = state.terrainImportUpload;
        if (!upload) return null;
        const drawn = Boolean(upload.drawn);
        return {
          drawn,
          confirmed: Boolean(upload.interpretation?.confirmed),
          name: String(upload.name || (drawn ? 'Your drawing' : 'Imported map')),
          label: drawn ? 'drawn map' : 'imported map',
        };
      }

      function renderFoundationMap(model) {
        const host = node('create-foundation-map');
        if (!host) return null;
        host.hidden = !model;
        if (!model) return null;
        const name = node('create-foundation-name');
        if (name) name.textContent = model.name;
        const status = node('create-foundation-state');
        if (status) {
          status.textContent = model.confirmed
            ? 'Its coastline replaces generated geography on the next run. Remove it to let CartoVox make the land instead.'
            : 'Its coastline is not confirmed yet. Review the map or remove it before you generate.';
        }
        host.classList?.toggle('needs-review', !model.confirmed);
        return model;
      }

      function renderContract() {
        const host = node('create-contract-inputs');
        const foundation = renderFoundationMap(foundationMapModel());
        if (!host) return '';
        // The world shape is two decisions. Naming only the geography here
        // made this contract line disagree with the strip above it and with
        // the world it actually describes.
        const geography = elements.headerPresetSelect?.selectedOptions?.[0]
          ?.textContent?.trim() || state.activePreset || 'World shape';
        const planet = context.planetProfileName?.() || '';
        const selection = planet ? `${geography} · ${planet}` : geography;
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
        if (!thesis) parts.push('next: describe your world');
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
        if (foundation) {
          parts.push(`${foundation.label} ${foundation.name}${
            foundation.confirmed ? '' : ' · not confirmed'}`);
        }
        host.textContent = parts.join(' · ');
        host.classList?.toggle('is-invalid', seed === null);
        elements.headerSeedInput?.setAttribute?.(
          'aria-invalid', String(seed === null));
        return host.textContent;
      }

      /* Create has several valid exits, but only one of them is the next
         step. Keep the brass treatment on that step instead of presenting
         Preview, Search and Generate as three simultaneous commitments. */
      function primaryActionModel() {
        const foundation = foundationMapModel();
        if (foundation && !foundation.confirmed) {
          return { stage: 'review-map', target: 'review-map' };
        }
        if (foundation?.confirmed) {
          return { stage: 'build-foundation', target: 'generate' };
        }

        const thesis = node('brief-thesis')?.value?.trim() || '';
        if (!thesis) return { stage: 'brief', target: null };

        const seed = seedValue();
        const preset = elements.headerPresetSelect?.value
          || state.activePreset || 'balanced';
        const allCandidates = Array.isArray(state.candidateWorlds)
          ? state.candidateWorlds : [];
        const candidateBrief = state.createCandidateBrief;
        const candidates = candidateBrief
          && candidateBrief !== briefSignature() ? [] : allCandidates;
        const selectedCandidate = seed !== null && candidates.some(candidate =>
          Number(candidate?.seed) === seed);
        if (selectedCandidate) {
          return { stage: 'build-candidate', target: 'generate' };
        }
        if (candidates.length) {
          return { stage: 'choose-candidate', target: null };
        }

        const preview = state.createPreviewInput;
        if (preview && preview.seed === seed && preview.preset === preset
            && preview.brief === briefSignature()) {
          return { stage: 'search', target: 'search' };
        }
        return { stage: 'preview', target: 'preview' };
      }

      function setPrimary(button, active) {
        if (!button?.classList) return;
        button.classList.toggle('btn-primary', active);
        button.classList.toggle('btn-ghost', !active);
        if (button.dataset) button.dataset.createPrimary = String(active);
      }

      function syncPrimaryAction() {
        const model = primaryActionModel();
        const targets = {
          preview: elements.btnQuickPreview,
          search: elements.btnRollBatch,
          generate: elements.btnGenerateFull,
          // The card's "Review map" button is gone -- it pointed at a panel
          // already on screen -- so the stage's primary is the control that
          // panel is waiting for.
          'review-map': doc.querySelector?.(
            '#import-workshop [data-confirm-import]:not([disabled])') || null,
        };
        Object.entries(targets).forEach(([name, button]) =>
          setPrimary(button, model.target === name));
        const contract = node('create-contract');
        if (contract?.dataset) contract.dataset.createPrimaryStage = model.stage;
        node('brief-thesis')?.classList?.toggle(
          'is-create-next-field', model.stage === 'brief');
        return model;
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
          || 'A saved world you can rebuild exactly';
        const consequence = node('create-generate-consequence');
        if (consequence) consequence.textContent = consequenceText;
        const output = node('create-output-summary');
        if (output) output.textContent = consequenceText;
        doc.querySelectorAll?.('.candidate-generate, #candidate-preview-generate')
          ?.forEach(button => { button.textContent = model.label; });
        renderContract();
        syncPrimaryAction();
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
          // Sent only when chosen, like the other author-only choices.
          ...(node('header-atlas-follow-regions')?.checked ? { region_plates: 'mine' } : {}),
          label_output: node('header-atlas-label-output')?.value || 'both',
          label_profile: node('header-atlas-label-profile')?.value || 'balanced',
          lake_profile: node('header-lake-display-profile')?.value || 'balanced',
          projection: node('header-map-projection')?.value || 'equal-earth',
          edition: editionValue(),
        };
      }

      function savePreferences() {
        const atlas = node('header-atlas');
        try {
          storage.setItem(CREATE_GENERATION_OPTIONS_KEY, JSON.stringify({
            tier: tierValue(),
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
            atlasFollowRegions: Boolean(node('header-atlas-follow-regions')?.checked),
            atlasEdition: editionValue(),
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
        const atlas = node('header-atlas');
        try {
          const saved = JSON.parse(
            storage.getItem(CREATE_GENERATION_OPTIONS_KEY) || '{}');
          if (TIER_VALUES.includes(saved.tier)) setTier(saved.tier);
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
          const edition = node('header-atlas-edition');
          if (edition && EDITION_VALUES.includes(saved.atlasEdition)) {
            edition.value = saved.atlasEdition;
          }
          const projection = node('header-map-projection');
          if (projection && ['equirectangular', 'equal-earth', 'robinson', 'mollweide',
            'mercator', 'gott', 'cahill', 'waterman']
            .includes(saved.mapProjection)) {
            projection.value = saved.mapProjection;
          }
          for (const [id, key] of [
            ['header-atlas-world', 'atlasWorld'],
            ['header-atlas-continents', 'atlasContinents'],
            ['header-atlas-regions', 'atlasRegions'],
            ['header-atlas-follow-regions', 'atlasFollowRegions'],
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
        if (TIER_VALUES.includes(options.tier)) setTier(options.tier);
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
        if (EDITION_VALUES.includes(atlas.edition)) {
          assign('header-atlas-edition', 'value', atlas.edition);
        }
        for (const [id, key] of [
          ['header-atlas-world', 'include_world'],
          ['header-atlas-continents', 'include_continents'],
          ['header-atlas-regions', 'include_regions'],
        ]) {
          if (typeof atlas[key] === 'boolean') assign(id, 'checked', atlas[key]);
        }
        if (['mine', 'hearths'].includes(atlas.region_plates)) {
          assign('header-atlas-follow-regions', 'checked', atlas.region_plates === 'mine');
        }
        syncAtlasOptions();
        return atlasOptions();
      }

      function resetPreferences() {
        const assign = (id, property, value) => {
          const control = node(id);
          if (control) control[property] = value;
        };
        setTier('full');
        assign('header-atlas', 'checked', true);
        assign('header-atlas-quality', 'value', 'publication');
        assign('header-atlas-label-output', 'value', 'both');
        assign('header-atlas-label-profile', 'value', 'balanced');
        assign('header-lake-display-profile', 'value', 'balanced');
        assign('header-map-projection', 'value', 'equal-earth');
        assign('header-atlas-world', 'checked', true);
        assign('header-atlas-continents', 'checked', true);
        assign('header-atlas-regions', 'checked', true);
        assign('header-atlas-follow-regions', 'checked', false);
        assign('header-atlas-edition', 'value', 'none');
        syncAtlasOptions();
        return atlasOptions();
      }

      async function cancelGeneration() {
        if (!state.activeJobId) {
          // The button is live from the moment the modal opens, but the job
          // has no id until the server has taken the upload and answered.
          // A click in that window used to do nothing at all; it is held
          // and sent as soon as the run has an id to cancel.
          if (!state.isGenerating) return false;
          state.cancelWhenStarted = true;
          if (elements.generationStepText) {
            elements.generationStepText.textContent =
              'Cancelling as soon as the run has started…';
          }
          return true;
        }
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
        (doc.querySelectorAll?.('input[name="header-tier"]') || []).forEach(
          radio => listen(radio, 'change', () => {
            savePreferences();
            syncAction();
          }));
        listen(node('header-atlas'), 'change', syncAtlasOptions);
        listen(node('header-atlas-label-output'), 'change', syncAtlasOptions);
        listen(node('header-atlas-edition'), 'change', syncAtlasOptions);
        doc.querySelectorAll?.(
          '#header-map-options select, #header-atlas-options input, '
            + '#header-atlas-options select')?.forEach(control =>
          listen(control, 'change', savePreferences));

        listen(elements.btnQuickPreview, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          state.activeSeed = seed;
          state.activePreset = elements.headerPresetSelect?.value;
          state.createPreviewInput = {
            seed,
            preset: state.activePreset || 'balanced',
            brief: briefSignature(),
          };
          previewSeed(state.activeSeed, state.activePreset);
          syncPrimaryAction();
          switchTab('studio');
        });
        listen(elements.btnGenerateFull, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          triggerFullGeneration(seed, elements.headerPresetSelect?.value);
        });
        listen(node('btn-create-remove-map'), 'click',
               () => context.removeImportMap?.());
        listen(elements.btnRollBatch, 'click', () => rollBatch(6));
        listen(elements.btnRollSimilar, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          rollBatch(24, seed);
        });
        listen(elements.headerSeedInput, 'input', () => {
          renderContract();
          syncPrimaryAction();
        });
        listen(elements.headerPresetSelect, 'change', syncPrimaryAction);
        listen(elements.btnCloseModal, 'click', () => {
          elements.generationModal?.classList?.add('hidden');
        });
        listen(elements.btnCancelGeneration, 'click', cancelGeneration);
        listen(elements.btnViewGeneratedWorld, 'click', async () => {
          const worldId = elements.generationModal?.dataset?.jobWorldId;
          const destination = elements.generationModal?.dataset?.jobDestination;
          if (worldId && state.activeWorldId !== worldId) {
            // Reading the finished world takes a moment; the button says
            // so rather than sitting there as if the click had missed.
            const open = () => context.openWorld?.(worldId);
            await (typeof interactionState?.track === 'function'
              ? interactionState.track(doc, open, {
                control: elements.btnViewGeneratedWorld, working: 'Opening…',
                notice: { title: 'Still opening the world', detail: 'Its maps and dossier are being read from the library.' },
              })
              : open());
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
        primaryActionModel,
        syncPrimaryAction,
        briefSignature,
        seedValue,
        renderContract,
        foundationMapModel,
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

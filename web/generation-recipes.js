/* Atlas Studio saved generation recipes and recoverable settings drafts. */
(function attachAtlasGenerationRecipes(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGenerationRecipes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function generationRecipesModule() {
    'use strict';

    const RECIPE_KEY = 'atlasStudio.recipes.v1';
    const SETTINGS_DRAFT_KEY = 'atlasStudio.settingsDraft.v1';
    const RECIPE_SCHEMA = 1;
    const MAX_RECIPES = 24;
    const MAX_RECIPE_NAME = 60;
    const MAX_RECIPE_BYTES = 64 * 1024;
    const AUTO_RECIPE_ID = 'recipe-auto';

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const storage = context.storage || {};
      const elements = context.elements || {};
      const urlApi = context.URL || {};
      const BlobClass = context.Blob;
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const collectSettingsOverrides = context.collectSettingsOverrides
        || (() => ({}));
      const requestTextInput = context.requestTextInput || (() => null);
      const renderPresetOptions = context.renderPresetOptions || (() => {});
      const syncPresetUI = context.syncPresetUI || (() => {});
      const loadSettingsSchema = context.loadSettingsSchema || (async () => {});
      const switchTab = context.switchTab || (() => {});
      const requestConfirmation = context.requestConfirmation
        || (async () => false);
      let settingsDraftReady = false;
      let settingsDraftTimer = null;
      const lifecycleListeners = [];

      function setDraftStatus(message, stateName = '') {
        const host = doc.getElementById?.('settings-draft-status');
        if (!host) return;
        host.textContent = message || '';
        if (host.dataset) host.dataset.state = stateName;
      }

      function orderRecipes(list) {
        const all = list || [];
        return all.filter(entry => entry.id === AUTO_RECIPE_ID).slice(0, 1)
          .concat(all.filter(entry => entry.id !== AUTO_RECIPE_ID)
            .slice(0, MAX_RECIPES));
      }

      function authoredRecipes() {
        return readRecipes().filter(entry => entry.id !== AUTO_RECIPE_ID);
      }

      function cleanRecipeName(value) {
        return String(value == null ? '' : value)
          .replace(/[\x00-\x1f\x7f]/g, ' ')
          .replace(/\s+/g, ' ')
          .trim()
          .slice(0, MAX_RECIPE_NAME);
      }

      function readRecipes() {
        try {
          const saved = JSON.parse(storage.getItem?.(RECIPE_KEY) || '[]');
          if (!Array.isArray(saved)) return [];
          const clean = saved
            .filter(entry => entry && typeof entry === 'object'
              && typeof entry.id === 'string' && cleanRecipeName(entry.name)
              && entry.overrides && typeof entry.overrides === 'object'
              && !Array.isArray(entry.overrides))
            .map(entry => ({
              schemaVersion: RECIPE_SCHEMA,
              id: entry.id,
              name: cleanRecipeName(entry.name),
              preset: typeof entry.preset === 'string'
                ? entry.preset : 'balanced',
              overrides: entry.overrides,
            }));
          return orderRecipes(clean);
        } catch (_error) {
          return [];
        }
      }

      function writeRecipes(recipes) {
        const safe = orderRecipes(recipes);
        try { storage.setItem?.(RECIPE_KEY, JSON.stringify(safe)); }
        catch (_error) { /* The recipe applies even if storage is unavailable. */ }
        return safe;
      }

      function newRecipeId(existing) {
        const taken = new Set((existing || []).map(recipe => recipe.id));
        let index = 1;
        while (taken.has(`recipe-${index}`)) index += 1;
        return `recipe-${index}`;
      }

      function currentRecipe() {
        const id = elements.headerPresetSelect?.value;
        return id ? readRecipes().find(entry => entry.id === id) || null : null;
      }

      function syncRecipeControls() {
        const mine = Boolean(currentRecipe());
        ['btn-settings-delete-recipe', 'btn-settings-export-recipe']
          .forEach(id => {
            const button = doc.getElementById?.(id);
            if (button) button.hidden = !mine;
          });
      }

      function validateRecipe(raw, existing) {
        const problems = [];
        const notes = [];
        if (typeof raw === 'string' && raw.length > MAX_RECIPE_BYTES) {
          return { recipe: null, notes, problems: [
            `That file is larger than the ${Math.round(
              MAX_RECIPE_BYTES / 1024)} KB a recipe may be.`,
          ] };
        }
        let source = raw;
        if (typeof raw === 'string') {
          try { source = JSON.parse(raw); }
          catch (_error) {
            return {
              recipe: null, notes,
              problems: ['That file is not valid JSON.'],
            };
          }
        }
        if (!source || typeof source !== 'object' || Array.isArray(source)) {
          return {
            recipe: null, notes,
            problems: ['A recipe must be a JSON object.'],
          };
        }
        const name = cleanRecipeName(source.name) || 'Imported recipe';
        const presets = new Set((state.presets || []).map(preset => preset.id));
        let preset = typeof source.preset === 'string'
          ? source.preset : 'balanced';
        if (presets.size && !presets.has(preset)) {
          notes.push(`Its preset "${preset}" is not one this Atlas has, so `
            + 'Balanced is used instead.');
          preset = 'balanced';
        }
        const overrides = {};
        const rawOverrides = source.overrides
          && typeof source.overrides === 'object'
          && !Array.isArray(source.overrides) ? source.overrides : null;
        if (!rawOverrides) {
          problems.push('That recipe has no settings in it.');
        } else {
          Object.entries(rawOverrides).forEach(([field, value]) => {
            if (!/^[a-z][a-z0-9_]*$/.test(field)) {
              notes.push(`"${cleanRecipeName(field)}" is not a setting name.`);
              return;
            }
            if (value === null || typeof value === 'object') {
              notes.push(`${field} was ignored: a setting cannot hold that.`);
              return;
            }
            overrides[field] = value;
          });
          if (!Object.keys(overrides).length) {
            problems.push('None of its settings could be read.');
          }
        }
        if ((existing || []).length >= MAX_RECIPES) {
          problems.push(
            `You already have ${MAX_RECIPES} recipes. Delete one first.`);
        }
        return {
          recipe: problems.length ? null : {
            schemaVersion: RECIPE_SCHEMA,
            id: newRecipeId(existing),
            name,
            preset,
            overrides,
          },
          problems,
          notes,
        };
      }

      function setRecipeStatus(message) {
        const host = doc.getElementById?.('settings-recipe-status');
        if (host) host.textContent = message || '';
      }

      function exportCurrentRecipe() {
        const recipe = currentRecipe();
        if (!recipe) {
          setRecipeStatus(
            'Choose one of your recipes in the World shape list first.');
          return;
        }
        try {
          const blob = new BlobClass([JSON.stringify({
            schemaVersion: RECIPE_SCHEMA,
            name: recipe.name,
            preset: recipe.preset,
            overrides: recipe.overrides,
          }, null, 2)], { type: 'application/json' });
          const url = urlApi.createObjectURL(blob);
          const link = doc.createElement?.('a');
          link.href = url;
          link.download = `${recipe.name.replace(/[^a-z0-9]+/gi, '-')
            .toLowerCase() || 'atlas-recipe'}.json`;
          link.click?.();
          urlApi.revokeObjectURL?.(url);
          setRecipeStatus(`Exported "${recipe.name}". The file holds its `
            + 'preset and the settings you changed — no worlds, no paths, '
            + 'nothing else.');
        } catch (_error) {
          setRecipeStatus('Could not start the download.');
        }
      }

      async function saveCurrentRecipe() {
        const overrides = collectSettingsOverrides();
        const count = Object.keys(overrides).length;
        if (!count) {
          setRecipeStatus('Nothing to save yet — this is the preset unchanged. '
            + 'Adjust a setting first.');
          return;
        }
        const recipes = readRecipes();
        if (authoredRecipes().length >= MAX_RECIPES) {
          setRecipeStatus(`You already have ${MAX_RECIPES} recipes. `
            + 'Delete one from the World shape list before saving another.');
          return;
        }
        const preset = state.activePreset || 'balanced';
        const presetName = (state.presets || [])
          .find(row => row.id === preset)?.name || preset;
        const suggested = `${presetName} · ${count} change${
          count === 1 ? '' : 's'}`;
        const name = cleanRecipeName(await requestTextInput({
          title: 'Name this recipe',
          description: `${count} setting${count === 1 ? '' : 's'} changed `
            + `from ${presetName}. The recipe stores those changes, not the `
            + 'whole configuration, so it keeps working if the preset itself '
            + 'is updated.',
          initial: suggested,
          confirmLabel: 'Save recipe',
        }));
        if (!name) return;
        const existing = recipes.findIndex(recipe =>
          recipe.id !== AUTO_RECIPE_ID && recipe.name === name);
        const record = {
          schemaVersion: RECIPE_SCHEMA,
          id: existing >= 0 ? recipes[existing].id : newRecipeId(recipes),
          name,
          preset,
          overrides,
        };
        if (existing >= 0) recipes[existing] = record;
        else recipes.push(record);
        writeRecipes(recipes);
        renderPresetOptions();
        if (elements.headerPresetSelect) {
          elements.headerPresetSelect.value = record.id;
        }
        syncRecipeControls();
        setRecipeStatus(`Saved "${name}". It is in the World shape list, `
          + 'under Your recipes.');
      }

      function rememberGenerationRecipe(preset) {
        const overrides = collectSettingsOverrides();
        if (!Object.keys(overrides).length) return null;
        const presetName = (state.presets || [])
          .find(row => row.id === preset)?.name || preset;
        const record = {
          schemaVersion: RECIPE_SCHEMA,
          id: AUTO_RECIPE_ID,
          name: cleanRecipeName(`Last generated · ${presetName}`),
          preset,
          overrides,
        };
        writeRecipes([record].concat(authoredRecipes()));
        renderPresetOptions();
        return record;
      }

      function writeSettingsDraft() {
        if (!settingsDraftReady) return;
        const overrides = {};
        Object.entries(collectSettingsOverrides())
          .forEach(([key, value]) => {
            if (state.settingsBaseline?.[key] !== undefined) {
              overrides[key] = value;
            }
          });
        try {
          if (!Object.keys(overrides).length) {
            storage.removeItem?.(SETTINGS_DRAFT_KEY);
            setDraftStatus('No unsaved Advanced changes.', 'empty');
            return;
          }
          storage.setItem?.(SETTINGS_DRAFT_KEY, JSON.stringify({
            schemaVersion: RECIPE_SCHEMA,
            preset: state.activePreset || 'balanced',
            selection: elements.headerPresetSelect?.value || null,
            overrides,
            savedAt: new Date().toISOString(),
          }));
          setDraftStatus(
            `Draft saved locally · ${Object.keys(overrides).length} change${
              Object.keys(overrides).length === 1 ? '' : 's'}`, 'saved');
        } catch (_error) { /* The sheet works even without persistent storage. */ }
      }

      function queueSettingsDraft() {
        if (settingsDraftTimer) cancel(settingsDraftTimer);
        settingsDraftTimer = schedule(writeSettingsDraft, 400);
      }

      function flushSettingsDraft() {
        if (settingsDraftTimer) {
          cancel(settingsDraftTimer);
          settingsDraftTimer = null;
        }
        writeSettingsDraft();
      }

      function readSettingsDraft() {
        try {
          const draft = JSON.parse(
            storage.getItem?.(SETTINGS_DRAFT_KEY) || 'null');
          if (!draft || typeof draft !== 'object' || Array.isArray(draft)) {
            return null;
          }
          const overrides = draft.overrides;
          if (!overrides || typeof overrides !== 'object'
              || Array.isArray(overrides)
              || !Object.keys(overrides).length) return null;
          return {
            preset: typeof draft.preset === 'string'
              ? draft.preset : 'balanced',
            selection: typeof draft.selection === 'string'
              ? draft.selection : null,
            overrides,
            savedAt: typeof draft.savedAt === 'string' ? draft.savedAt : null,
          };
        } catch (_error) {
          return null;
        }
      }

      function forgetSettingsDraft() {
        try { storage.removeItem?.(SETTINGS_DRAFT_KEY); }
        catch (_error) { /* Nothing to clear is the same outcome. */ }
        setDraftStatus('No unsaved Advanced changes.', 'empty');
      }

      async function restoreSettingsDraft() {
        const draft = readSettingsDraft();
        settingsDraftReady = true;
        if (!draft) {
          setDraftStatus('No unsaved Advanced changes.', 'empty');
          return null;
        }
        const presets = new Set((state.presets || []).map(entry => entry.id));
        if (presets.size && !presets.has(draft.preset)) {
          forgetSettingsDraft();
          return;
        }
        syncPresetUI(draft.preset);
        await loadSettingsSchema({
          reset: true, values: draft.overrides,
        });
        const recipe = draft.selection
          && readRecipes().find(entry => entry.id === draft.selection);
        if (recipe && elements.headerPresetSelect) {
          elements.headerPresetSelect.value = recipe.id;
          syncRecipeControls();
        }
        const count = Object.keys(draft.overrides).length;
        setDraftStatus(
          `Recovered ${count} Advanced change${count === 1 ? '' : 's'} from `
          + 'the temporary local draft.', 'recovered');
        return draft;
      }

      function installDraftLifecycle() {
        const add = (target, type, handler) => {
          if (!target?.addEventListener) return;
          target.addEventListener(type, handler);
          lifecycleListeners.push([target, type, handler]);
        };
        add(win, 'pagehide', flushSettingsDraft);
        add(doc, 'visibilitychange', () => {
          if (doc.visibilityState === 'hidden') flushSettingsDraft();
        });
      }

      function setGenerationRecipeNote(record) {
        const host = doc.getElementById?.('generation-recipe-note');
        const text = doc.getElementById?.('generation-recipe-text');
        if (!host || !text) return;
        if (!record) {
          host.classList.add('hidden');
          text.textContent = '';
          return;
        }
        const count = Object.keys(record.overrides).length;
        text.textContent = `Not what you wanted? The ${count} setting${
          count === 1 ? '' : 's'} behind this run are saved as `
          + `"${record.name}", in the World shape list.`;
        host.classList.remove('hidden');
      }

      async function applyRecipe(recipeId) {
        const recipe = readRecipes().find(entry => entry.id === recipeId);
        if (!recipe) return false;
        syncPresetUI(recipe.preset);
        await loadSettingsSchema({
          reset: true, values: recipe.overrides,
        });
        if (elements.headerPresetSelect) {
          elements.headerPresetSelect.value = recipe.id;
        }
        syncRecipeControls();
        const applied = Object.keys(collectSettingsOverrides()).length;
        const asked = Object.keys(recipe.overrides).length;
        setRecipeStatus(applied === asked
          ? `Loaded "${recipe.name}" — ${applied} setting${
            applied === 1 ? '' : 's'} changed from its preset.`
          : `Loaded "${recipe.name}" — ${applied} of ${asked} settings `
            + 'applied. The rest are no longer part of Atlas.');
        return true;
      }

      async function adjustGeneratedRecipe() {
        const record = readRecipes().find(
          entry => entry.id === AUTO_RECIPE_ID);
        if (!record) return;
        elements.generationModal?.classList.add('hidden');
        switchTab('settings');
        await applyRecipe(record.id);
      }

      function overridesAreSaved(preset, overrides) {
        const keys = Object.keys(overrides);
        return readRecipes().some(recipe => recipe.preset === preset
          && Object.keys(recipe.overrides).length === keys.length
          && keys.every(key => String(recipe.overrides[key])
            === String(overrides[key])));
      }

      async function confirmPresetChange(label) {
        const overrides = collectSettingsOverrides();
        const count = Object.keys(overrides).length;
        if (!count) return true;
        if (overridesAreSaved(
          state.activePreset || 'balanced', overrides)) return true;
        return requestConfirmation({
          eyebrow: 'Change world shape',
          title: `Discard ${count} changed setting${count === 1 ? '' : 's'}?`,
          description: `${label} comes with its own value for every setting, `
            + `so the ${count} you changed cannot come with it. To keep them, `
            + 'cancel and use "Save as recipe" in Advanced Settings first.',
          confirmLabel: 'Discard and switch',
        });
      }

      function dispose() {
        if (settingsDraftTimer) cancel(settingsDraftTimer);
        settingsDraftTimer = null;
        lifecycleListeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      installDraftLifecycle();

      return Object.freeze({
        schemaVersion: RECIPE_SCHEMA,
        maxRecipes: MAX_RECIPES,
        maxRecipeBytes: MAX_RECIPE_BYTES,
        orderRecipes,
        authoredRecipes,
        cleanRecipeName,
        readRecipes,
        writeRecipes,
        newRecipeId,
        currentRecipe,
        syncRecipeControls,
        validateRecipe,
        exportCurrentRecipe,
        setRecipeStatus,
        saveCurrentRecipe,
        rememberGenerationRecipe,
        writeSettingsDraft,
        queueSettingsDraft,
        flushSettingsDraft,
        readSettingsDraft,
        forgetSettingsDraft,
        restoreSettingsDraft,
        setDraftStatus,
        setGenerationRecipeNote,
        adjustGeneratedRecipe,
        overridesAreSaved,
        confirmPresetChange,
        applyRecipe,
        dispose,
      });
    }

    return { create };
  }));

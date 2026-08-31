/* Atlas Studio Create preset loading, rendering, and selection lifecycle. */
(function attachAtlasCreatePresets(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreatePresets = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createPresetsModule() {
    'use strict';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const logError = context.logError || (() => {});
      const confirmPresetChange = context.confirmPresetChange
        || (async () => true);
      const listeners = [];
      let initialized = false;
      let loadVersion = 0;
      let interactionVersion = 0;
      let selectionBeforeChange = null;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function sync(preset) {
        state.activePreset = preset || 'balanced';
        if (elements.headerPresetSelect) {
          elements.headerPresetSelect.value = state.activePreset;
        }
        (elements.presetPills || doc).querySelectorAll?.('.pill-btn')
          ?.forEach(pill => {
            pill.classList?.toggle(
              'active', pill.dataset.preset === state.activePreset);
          });
        context.renderContract?.();
        return state.activePreset;
      }

      function restoreSelection(select, selected) {
        if (!select || !selected) return false;
        const options = Array.from(select.options || []);
        const stillThere = options.some(option => option.value === selected);
        if (stillThere) select.value = selected;
        return stillThere;
      }

      function renderOptions() {
        const select = elements.headerPresetSelect;
        if (!select) return [];
        const recipes = context.readRecipes?.() || [];
        const selected = select.value;
        select.replaceChildren?.();
        const builtIn = doc.createElement('optgroup');
        builtIn.label = 'Built-in';
        (state.presets || []).forEach(preset => {
          const option = doc.createElement('option');
          option.value = preset.id;
          option.textContent = preset.name;
          builtIn.appendChild(option);
        });
        select.appendChild?.(builtIn);
        if (recipes.length) {
          const mine = doc.createElement('optgroup');
          mine.label = 'Your recipes';
          recipes.forEach(recipe => {
            const option = doc.createElement('option');
            option.value = recipe.id;
            option.textContent = recipe.name;
            mine.appendChild(option);
          });
          select.appendChild?.(mine);
        }
        restoreSelection(select, selected);
        return recipes;
      }

      function renderPills() {
        const host = elements.presetPills;
        if (!host) return [];
        const geographyIds = context.geographyIds?.();
        const shown = geographyIds
          ? (state.presets || []).filter(preset => geographyIds.has(preset.id))
          : (state.presets || []);
        const buttons = shown.map(preset => {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = `pill-btn${
            preset.id === state.activePreset ? ' active' : ''}`;
          button.dataset.preset = preset.id;
          button.textContent = preset.name;
          return button;
        });
        host.replaceChildren?.(...buttons);
        return shown;
      }

      async function load() {
        const version = ++loadVersion;
        try {
          const response = await request('/api/presets');
          const data = await response.json();
          if (!initialized || version !== loadVersion) return [];
          if (!response.ok) {
            throw new Error(data.error || 'preset catalog failed');
          }
          state.presets = data.presets || [];
          renderOptions();
          try {
            await context.loadPlanetTaxonomy?.();
          } catch (_) {
            // All presets remain reachable through the select if taxonomy is
            // temporarily unavailable; only the shortcut row is less filtered.
          }
          if (!initialized || version !== loadVersion) return [];
          renderPills();
          return state.presets;
        } catch (error) {
          if (initialized && version === loadVersion) {
            logError('Failed to load presets:', error);
          }
          return [];
        }
      }

      async function choosePill(event) {
        const pill = event.target?.closest?.('.pill-btn[data-preset]');
        if (!pill || !elements.presetPills?.contains?.(pill)) return;
        const version = ++interactionVersion;
        const confirmed = await confirmPresetChange(
          pill.textContent.trim() || 'That shape');
        if (!initialized || version !== interactionVersion || !confirmed) {
          return false;
        }
        sync(pill.dataset.preset);
        context.applyStarterBrief?.(state.activePreset, false);
        context.loadSettingsSchema?.({ reset: true });
        context.resolvePlanetComposition?.();
      }

      function rememberSelection(event) {
        selectionBeforeChange = event.target?.value || null;
      }

      async function chooseSelect(event) {
        const select = event.target;
        const version = ++interactionVersion;
        const label = select.selectedOptions?.[0]?.textContent?.trim()
          || 'That shape';
        const confirmed = await confirmPresetChange(label);
        if (!initialized || version !== interactionVersion) return false;
        if (!confirmed) {
          select.value = selectionBeforeChange
            || state.activePreset || 'balanced';
          return false;
        }
        const appliedRecipe = await context.applyRecipe?.(select.value);
        if (!initialized || version !== interactionVersion) return false;
        if (appliedRecipe) return true;
        sync(select.value);
        context.applyStarterBrief?.(state.activePreset, false);
        context.loadSettingsSchema?.({ reset: true });
        context.syncRecipeControls?.();
        context.setRecipeStatus?.('');
        return true;
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        listen(elements.presetPills, 'click', choosePill);
        listen(elements.headerPresetSelect, 'focus', rememberSelection);
        listen(elements.headerPresetSelect, 'change', chooseSelect);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        loadVersion += 1;
        interactionVersion += 1;
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      const controller = Object.freeze({
        init,
        dispose,
        sync,
        load,
        renderOptions,
        renderPills,
        restoreSelection,
        choosePill,
        chooseSelect,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return { create };
  }));

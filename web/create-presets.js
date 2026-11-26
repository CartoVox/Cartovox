/* CartoVox Create preset loading, rendering, and selection lifecycle. */
(function attachAtlasCreatePresets(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreatePresets = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createPresetsModule() {
    'use strict';
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // The presets' names and tips as the reader's language says them: the
    // catalogue carries each one's message beside its English
    // (world/ui_text.py sidecars).
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;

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
      let catalog = [];

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function sync(preset) {
        state.activePreset = preset || 'balanced';
        if (elements.headerPresetSelect) {
          // The list carries the current shape as one option rather than all
          // nine, so that option is rebuilt whenever the shape changes.
          renderOptions();
          elements.headerPresetSelect.value = state.activePreset;
        }
        (elements.presetPills || doc).querySelectorAll?.('.pill-btn')
          ?.forEach(pill => {
            pill.classList?.toggle(
              'active', pill.dataset.preset === state.activePreset);
          });
        renderComposedName();
        context.renderContract?.();
        return state.activePreset;
      }

      /* The strip reads both decisions back: how the land is arranged, and
         what kind of planet it sits on. A world shape that named only one of
         them was the reason choosing "Glaciated / Ice Age" from the strip
         left the brief's own pills still claiming an Earth-like planet. */
      function renderComposedName() {
        const button = doc.getElementById?.('header-preset-open');
        if (!button) return;
        const profile = context.currentPlanetProfile?.();
        const planet = context.planetProfileName?.(profile);
        const left = shapeName();
        button.textContent = planet ? `${left} · ${planet}` : left;
        button.title = planet
          ? t('{shape} land on a {planet} planet', { shape: left, planet: planet.toLowerCase() })
          : t('{shape} — change it under Land', { shape: left });
      }

      function restoreSelection(select, selected) {
        if (!select || !selected) return false;
        const options = Array.from(select.options || []);
        const stillThere = options.some(option => option.value === selected);
        if (stillThere) select.value = selected;
        return stillThere;
      }

      /* Geographies only. The list used to hold both families at once, so
         picking a planet from it set state.activePreset to something the
         resolver refuses ("no geography preset named ice_age"), left no
         geography pill lit and left the Planet type row still reading
         "Earth-like". The planet is chosen from its own row. */
      function geographies() {
        const known = context.geographyIds?.();
        const all = state.presets || [];
        return known ? all.filter(preset => known.has(preset.id)) : all;
      }

      /* The shape the sheet is on, as an option, so this control can still
         hold and report it. The nine geographies are not listed: the pills
         directly above are already the whole list, and offering the same
         choice twice in one panel is what this control was moved out of the
         strip to stop doing. */
      /* The shape's own name: what the current-shape option is called. */
      function geographyName() {
        const id = state.activePreset || 'balanced';
        const recipes = context.readRecipes?.() || [];
        const named = recipes.find(entry => entry.id === id)
          || geographies().find(preset => preset.id === id);
        return named?.name || t('World shape');
      }

      /* What the sheet is working from, which is the recipe when one is
         loaded. The contract line reads the selected option and would say
         "My coast world" while the strip beside it said "Fjordland / Long
         Coasts" -- two names for one thing, which is the disagreement this
         control was rebuilt to end. */
      function shapeName() {
        const loaded = (context.readRecipes?.() || []).find(
          entry => entry.id === elements.headerPresetSelect?.value);
        return loaded ? loaded.name : geographyName();
      }

      /* Its plain name, with nothing added: the contract line and the change
         confirmation both read this option's text, and a "Current ·" prefix
         reached the sheet as "Inputs · Current · Balanced Earth-like". */
      function currentShapeOption() {
        const option = doc.createElement('option');
        option.value = state.activePreset || 'balanced';
        option.textContent = geographyName();
        return option;
      }

      function renderOptions() {
        const select = elements.headerPresetSelect;
        if (!select) return [];
        const recipes = context.readRecipes?.() || [];
        const selected = select.value;
        select.replaceChildren?.();
        select.appendChild?.(currentShapeOption());
        if (recipes.length) {
          const mine = doc.createElement('optgroup');
          mine.label = t('Your recipes');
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
        const shown = geographies();
        const buttons = shown.map(preset => {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = `pill-btn${
            preset.id === state.activePreset ? ' active' : ''}`;
          button.dataset.preset = preset.id;
          button.textContent = preset.name;
          // What the shape makes, from the preset's own entry. A native
          // title, so ui-hints carries it into the shared tooltip; the pills
          // are rebuilt rather than retitled, so it never goes stale.
          const tip = preset.tip || preset.description;
          if (tip) button.title = tip;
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
            throw new Error(data.error || t('preset catalogue failed'));
          }
          catalog = data.presets || [];
          state.presets = sayAll(catalog);
          try {
            // Before the options, not after: the taxonomy is what says which
            // presets are geographies, and a list rendered without it holds
            // the planetary family too — which is the mix this removed.
            await context.loadPlanetTaxonomy?.();
          } catch (_) {
            // All presets remain reachable through the select if taxonomy is
            // temporarily unavailable; only the shortcut row is less filtered.
          }
          if (!initialized || version !== loadVersion) return [];
          renderOptions();
          renderPills();
          renderComposedName();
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
        if (appliedRecipe) {
          // A recipe is applied by its own controller, which does not come
          // back through sync; the strip still has to say what is loaded.
          renderComposedName();
          context.renderContract?.();
          return true;
        }
        sync(select.value);
        context.applyStarterBrief?.(state.activePreset, false);
        context.loadSettingsSchema?.({ reset: true });
        context.syncRecipeControls?.();
        context.setRecipeStatus?.('');
        return true;
      }

      /* The world shape's name opens the brief's Land section, where the
         shape is chosen, rather than being another place to choose it. */
      function openPlanetAndGeography() {
        context.switchTab?.('explorer');
        const pills = doc.getElementById?.('preset-pills');
        globalThis.AtlasCreateWorkspaceController?.revealStageOf?.(pills);
        (pills?.querySelector?.('.pill-btn.active') || pills?.querySelector?.('.pill-btn'))
          ?.focus?.({ preventScroll: true });
      }

      /* A language switch says the names again: every reader of
         state.presets (the pills, the strip, a recipe's suggested name)
         then reads them in the new language. */
      function sayAgain() {
        if (!catalog.length) return;
        state.presets = sayAll(catalog);
        renderOptions();
        renderPills();
        renderComposedName();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        listen(doc.defaultView, 'atlas:interface-language-changed', sayAgain);
        listen(elements.presetPills, 'click', choosePill);
        listen(elements.headerPresetSelect, 'focus', rememberSelection);
        listen(elements.headerPresetSelect, 'change', chooseSelect);
        listen(doc.getElementById?.('header-preset-open'), 'click',
               openPlanetAndGeography);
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
        renderComposedName,
        restoreSelection,
        choosePill,
        chooseSelect,
        openPlanetAndGeography,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return { create };
  }));

/* CartoVox saved generation recipes and recoverable settings drafts.

   A recipe is the Create sheet as it stood: the preset and the settings
   changed from it, and — since world recipes — the seed, World Brief,
   realm roster, tectonic intent, foundation map and output choices
   saved with them. One Save keeps all of it in the World shape list, one
   Export writes the world-recipe file, and one Import reads either that
   file or the older settings-only file. */
(function attachAtlasGenerationRecipes(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGenerationRecipes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function generationRecipesModule() {
    'use strict';

    const RECIPE_KEY = 'cartovox.recipes.v1';
    const SETTINGS_DRAFT_KEY = 'cartovox.settingsDraft.v1';
    const RECIPE_SCHEMA = 2;
    const MAX_RECIPES = 24;
    const MAX_RECIPE_NAME = 60;
    /* A settings-only file is a few kilobytes; a world recipe can carry a
       foundation map, so the file bound matches the world-recipe importer. */
    const MAX_RECIPE_BYTES = 48 * 1024 * 1024;
    /* The saved list lives in localStorage, so a map larger than this is
       not kept in the list; the recipe still holds everything else. */
    const MAX_STORED_TERRAIN_BYTES = 1024 * 1024;
    const WORLD_RECIPE_KIND = 'cartovox-world-recipe';
    const WORLD_KEYS = Object.freeze([
      'seed', 'brief', 'nation_brief', 'tectonic_intent', 'tier', 'atlas', 'memory_profile',
      'atlas_options', 'terrain_import',
    ]);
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
      const openAdvancedSettings = context.openAdvancedSettings
        || (() => switchTab('explorer'));
      const requestConfirmation = context.requestConfirmation
        || (async () => false);
      const collectWorldRecipe = context.collectWorldRecipe || null;
      const applyWorldRecipe = context.applyWorldRecipe || null;
      const importWorldRecipe = context.importWorldRecipe || null;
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
              ...(entry.world && typeof entry.world === 'object'
                && !Array.isArray(entry.world)
                ? { world: storedWorld(entry.world) } : {}),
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

      /* Point the World shape picker at a saved recipe. Only after its
         preset has been synced and the schema loaded under that preset. */
      function selectRecipeInPicker(recipe) {
        if (elements.headerPresetSelect) {
          elements.headerPresetSelect.value = recipe.id;
        }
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
        renderRecipeList();
      }

      /* The saved recipes, listed where Save, Export and Import live. The
         World shape picker holds the same list, but a recipe saved in
         Advanced settings has to show up in Advanced settings, or the save
         looks like it did nothing. One row per recipe; the row loads it. */
      function renderRecipeList() {
        const host = doc.getElementById?.('settings-recipe-list');
        if (!host || !host.replaceChildren) return [];
        const recipes = readRecipes();
        const selected = elements.headerPresetSelect?.value || null;
        const presetName = id => (state.presets || [])
          .find(row => row.id === id)?.name || id;
        if (!recipes.length) {
          const empty = doc.createElement('p');
          empty.className = 'recipe-list-empty side-note';
          empty.textContent = 'No saved recipes yet.';
          empty.dataset.keepNote = '';
          host.replaceChildren(empty);
          return recipes;
        }
        const rows = recipes.map((recipe) => {
          const row = doc.createElement('li');
          row.className = 'recipe-row';
          if (recipe.id === selected) row.classList?.add('is-current');
          const load = doc.createElement('button');
          load.type = 'button';
          load.className = 'recipe-row-load';
          load.dataset.recipeId = recipe.id;
          if (recipe.id === selected) load.setAttribute?.('aria-current', 'true');
          const name = doc.createElement('strong');
          name.textContent = recipe.name;
          const meta = doc.createElement('span');
          const count = Object.keys(recipe.overrides || {}).length;
          meta.textContent = recipe.world
            ? describeWorld(recipe.world, count)
            : `${count} setting${count === 1 ? '' : 's'} on ${presetName(recipe.preset)}`;
          load.title = recipe.id === selected
            ? 'This recipe is loaded on the sheet'
            : 'Load this recipe onto the Create sheet';
          load.append?.(name, meta);
          row.appendChild(load);
          return row;
        });
        host.replaceChildren(...rows);
        return recipes;
      }

      /* One listener on the list host: a row loads its recipe. */
      function installRecipeList() {
        const host = doc.getElementById?.('settings-recipe-list');
        if (!host?.addEventListener) return;
        host.addEventListener('click', (event) => {
          const button = event.target?.closest?.('[data-recipe-id]');
          if (!button) return;
          const id = button.dataset?.recipeId;
          if (id) applyRecipe(id);
        });
      }

      /* The world part of a record, bounded for localStorage. A map above
         the stored limit is dropped from the list only; the interpretation
         stays so the sheet can say what is missing. */
      function storedWorld(world) {
        const source = world && typeof world === 'object' ? world : {};
        const out = {};
        if (Number.isInteger(source.seed)) out.seed = source.seed;
        ['brief', 'nation_brief', 'tectonic_intent', 'atlas_options', 'variation_choices'].forEach((key) => {
          if (source[key] && typeof source[key] === 'object' && !Array.isArray(source[key])) {
            out[key] = JSON.parse(JSON.stringify(source[key]));
          }
        });
        if (['sketch', 'quick', 'full'].includes(source.tier)) {
          out.tier = source.tier;
        }
        if (typeof source.atlas === 'boolean') out.atlas = source.atlas;
        if (['standard', 'low_memory'].includes(source.memory_profile)) out.memory_profile = source.memory_profile;
        const terrain = source.terrain_import;
        if (terrain && typeof terrain === 'object') {
          const dataUrl = typeof terrain.data_url === 'string'
            && terrain.data_url.length <= MAX_STORED_TERRAIN_BYTES
            ? terrain.data_url : '';
          out.terrain_import = {
            name: String(terrain.name || ''),
            size: dataUrl.length,
            data_url: dataUrl,
            interpretation: {
              ...(terrain.interpretation && typeof terrain.interpretation === 'object'
                ? terrain.interpretation : {}),
              confirmed: false,
            },
            ...(terrain.drawn && typeof terrain.drawn === 'object'
              ? { drawn: JSON.parse(JSON.stringify(terrain.drawn)) } : {}),
            ...(terrain.traced && typeof terrain.traced === 'object'
              ? { traced: JSON.parse(JSON.stringify(terrain.traced)) } : {}),
          };
          // Guide layers share the foundation's storage allowance: a guide
          // that does not fit is left out, like an oversized map.
          const guides = terrain.guides && typeof terrain.guides === 'object' ? terrain.guides : null;
          if (guides && dataUrl) {
            let room = MAX_STORED_TERRAIN_BYTES - dataUrl.length;
            const kept = { follow_biomes: guides.follow_biomes !== false };
            // Every guide kind the import reads (world/import_guides.py).
            const kinds = ['height', 'biome', 'koppen', 'tectonic'];
            kinds.forEach((kind) => {
              const url = typeof guides[kind]?.data_url === 'string' ? guides[kind].data_url : '';
              if (url && url.length <= room) {
                kept[kind] = { name: String(guides[kind].name || ''), size: url.length, data_url: url };
                if (kind === 'tectonic') {
                  // The format, and how painted lines were read and placed.
                  kept[kind].format = guides[kind].format || 'boundary-lines';
                  if (kept[kind].format === 'painted-lines') {
                    ['line_colour', 'tolerance', 'gap', 'placement'].forEach((key) => {
                      if (guides[kind][key] !== undefined && guides[kind][key] !== null) {
                        kept[kind][key] = JSON.parse(JSON.stringify(guides[kind][key]));
                      }
                    });
                  }
                }
                room -= url.length;
              }
            });
            if (kinds.some(kind => kept[kind])) out.terrain_import.guides = kept;
          }
        }
        return out;
      }

      /* A saved record as the world-recipe document the server and the
         world-recipe importer both understand. */
      function worldFromRecord(record) {
        const world = record.world || {};
        return {
          kind: WORLD_RECIPE_KIND,
          schema_version: 1,
          world_name: record.name,
          seed: Number.isInteger(world.seed) ? world.seed : null,
          preset: record.preset,
          overrides: { ...(record.overrides || {}) },
          brief: world.brief || null,
          nation_brief: world.nation_brief || null,
          tectonic_intent: world.tectonic_intent || null,
          tier: ['sketch', 'quick', 'full'].includes(world.tier)
            ? world.tier : 'full',
          atlas: world.atlas !== false,
          memory_profile: world.memory_profile || 'standard',
          atlas_options: world.atlas_options || {},
          variation_choices: world.variation_choices || null,
          terrain_import: world.terrain_import?.data_url ? world.terrain_import : null,
          notes: [],
        };
      }

      function recordFromWorld(recipe, name, id) {
        return {
          schemaVersion: RECIPE_SCHEMA,
          id,
          name,
          preset: recipe.preset || 'balanced',
          overrides: { ...(recipe.overrides || {}) },
          world: storedWorld(recipe),
        };
      }

      /* One line for a save prompt or a status: what the sheet holds. */
      function describeWorld(world, count) {
        const parts = [];
        if (Number.isInteger(world?.seed)) parts.push(`seed ${world.seed}`);
        parts.push(`${count} setting${count === 1 ? '' : 's'}`);
        if (world?.brief) {
          parts.push(String(world.brief.thesis || '').trim()
            ? 'the brief and thesis' : 'the brief');
        }
        const realms = world?.nation_brief?.realms?.length || 0;
        if (realms) parts.push(`a realm roster of ${realms} realm${realms === 1 ? '' : 's'}`);
        if (world?.tectonic_intent) parts.push('a tectonic intent');
        if (world?.terrain_import?.data_url) {
          parts.push(world.terrain_import.drawn ? 'the drawn map' : 'the imported map');
        } else if (world?.terrain_import) {
          parts.push('the map interpretation (map not kept)');
        }
        if (world) {
          parts.push(world.tier === 'sketch' ? 'Sketch output'
            : world.tier === 'quick' ? 'Quick output' : 'full output');
        }
        return parts.join(', ');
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
          notes.push(`Its preset "${preset}" is not one this CartoVox has, so `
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
          const payload = worldFromRecord(recipe);
          payload.exported_at = Math.floor(Date.now() / 1000);
          const blob = new BlobClass([JSON.stringify(payload, null, 2)],
            { type: 'application/json' });
          const url = urlApi.createObjectURL(blob);
          const link = doc.createElement?.('a');
          link.href = url;
          link.download = `${recipe.name.replace(/[^a-z0-9]+/gi, '-')
            .replace(/^-+|-+$/g, '').toLowerCase() || 'atlas-recipe'}.atlas-recipe.json`;
          link.click?.();
          urlApi.revokeObjectURL?.(url);
          const count = Object.keys(recipe.overrides || {}).length;
          setRecipeStatus(`Exported "${recipe.name}": ${
            describeWorld(recipe.world, count)} on the ${recipe.preset} preset. `
            + 'Anyone with CartoVox can import it in Create — no worlds, no paths, '
            + 'nothing else.');
        } catch (_error) {
          setRecipeStatus('Could not start the download.');
        }
      }

      async function saveCurrentRecipe() {
        const overrides = collectSettingsOverrides();
        const count = Object.keys(overrides).length;
        const world = collectWorldRecipe ? collectWorldRecipe() : null;
        if (!count && !world) {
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
        const stored = world ? storedWorld(world) : null;
        const mapDropped = Boolean(world?.terrain_import?.data_url
          && !stored?.terrain_import?.data_url);
        const name = cleanRecipeName(await requestTextInput({
          title: 'Name this recipe',
          description: world
            ? `Saves the whole Create sheet: ${describeWorld(stored, count)} on `
              + `${presetName}. The settings are stored as changes, not the `
              + 'whole configuration, so the recipe keeps working if the '
              + 'preset itself is updated. Loading it later restores all of it; '
              + 'nothing generates until you ask.'
              + (mapDropped ? ' The foundation map is too large to keep in the '
                + 'list; export the world itself to share it.' : '')
            : `${count} setting${count === 1 ? '' : 's'} changed `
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
          ...(stored ? { world: stored } : {}),
        };
        if (existing >= 0) recipes[existing] = record;
        else recipes.push(record);
        writeRecipes(recipes);
        renderPresetOptions();
        if (elements.headerPresetSelect) {
          elements.headerPresetSelect.value = record.id;
        }
        syncRecipeControls();
        setRecipeStatus(`Saved "${name}". It is listed below and in the `
          + 'World shape list; Export recipe writes it as a file.'
          + (mapDropped ? ' The foundation map was not kept in the list.' : ''));
      }

      /* ---- one Import for both kinds of file ---------------------------- */

      async function importSettingsRecipe(raw) {
        const recipes = readRecipes();
        const check = validateRecipe(raw, authoredRecipes());
        if (!check.recipe) {
          setRecipeStatus(['That recipe was not imported:', ...check.problems]
            .join(' '));
          return null;
        }
        const fields = Object.keys(check.recipe.overrides).length;
        if (!await requestConfirmation({
          eyebrow: 'Import recipe',
          title: `Import "${check.recipe.name}"?`,
          description: `${fields} setting${fields === 1 ? '' : 's'} on top of `
            + `the ${check.recipe.preset} preset. It is saved to your list and `
            + 'loaded onto the sheet; nothing generates until you ask.'
            + (check.notes.length ? ` ${check.notes.join(' ')}` : ''),
          // Distinct from the toolbar button that opened the picker, so
          // the two are never the same word in two places at once.
          confirmLabel: 'Import and load',
        })) return null;
        recipes.push(check.recipe);
        writeRecipes(recipes);
        renderPresetOptions();
        await applyRecipe(check.recipe.id);
        return check;
      }

      async function importWorldRecipeRaw(raw, fileName) {
        if (!importWorldRecipe) {
          setRecipeStatus('World recipes cannot be loaded here.');
          return null;
        }
        const label = cleanRecipeName(raw.world_name)
          || cleanRecipeName(String(fileName || '').replace(/\.[^.]*$/, ''))
          || 'Imported recipe';
        // The world-recipe importer validates on the server, confirms, and
        // applies. Only then is the recipe kept in the list.
        const result = await importWorldRecipe(raw, {
          includeSeed: true, label, eyebrow: 'Import recipe',
          confirmLabel: 'Import and load',
        });
        if (!result?.recipe) return null;
        const recipes = readRecipes();
        if (authoredRecipes().length < MAX_RECIPES) {
          const record = recordFromWorld(result.recipe, label, newRecipeId(recipes));
          writeRecipes(recipes.concat([record]));
          renderPresetOptions();
          if (elements.headerPresetSelect) {
            elements.headerPresetSelect.value = record.id;
          }
          syncRecipeControls();
        } else {
          setRecipeStatus(`Loaded "${label}". Your recipe list is full, so it `
            + 'was not saved as a recipe.');
        }
        return result;
      }

      /* Parsed as data, then routed by what it is: a world recipe goes
         through the world-recipe importer, an older settings-only file
         through the settings validator. Choosing a file never changes the
         sheet on its own; both paths confirm first. */
      async function importRecipeText(text, fileName = '') {
        if (typeof text === 'string' && text.length > MAX_RECIPE_BYTES) {
          setRecipeStatus(`That file is larger than the ${Math.round(
            MAX_RECIPE_BYTES / 1024 / 1024)} MB a recipe may be.`);
          return null;
        }
        let raw;
        try {
          raw = JSON.parse(String(text));
        } catch (_error) {
          setRecipeStatus('That file is not valid JSON.');
          return null;
        }
        const isWorld = raw && typeof raw === 'object' && !Array.isArray(raw)
          && raw.kind === WORLD_RECIPE_KIND;
        return isWorld
          ? importWorldRecipeRaw(raw, fileName)
          : importSettingsRecipe(raw);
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
        renderRecipeList();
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
        renderRecipeList();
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
        const discover = doc?.getElementById?.('collection-discover');
        if (discover) discover.checked = false;
        const recipe = readRecipes().find(entry => entry.id === recipeId);
        if (!recipe) return false;
        if (recipe.world && applyWorldRecipe) {
          // Everything the recipe was saved with, in the order the sheet
          // expects; the current tab stays put.
          await applyWorldRecipe(worldFromRecord(recipe),
            { includeSeed: true, stay: true });
          selectRecipeInPicker(recipe);
          syncRecipeControls();
          const count = Object.keys(collectSettingsOverrides()).length;
          setRecipeStatus(`Loaded "${recipe.name}" — ${
            describeWorld(recipe.world, count)}.`);
          return true;
        }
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
            + 'applied. The rest are no longer part of CartoVox.');
        return true;
      }

      async function adjustGeneratedRecipe() {
        const record = readRecipes().find(
          entry => entry.id === AUTO_RECIPE_ID);
        if (!record) return;
        elements.generationModal?.classList.add('hidden');
        await openAdvancedSettings();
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
      installRecipeList();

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
        renderRecipeList,
        validateRecipe,
        exportCurrentRecipe,
        setRecipeStatus,
        saveCurrentRecipe,
        importRecipeText,
        importSettingsRecipe,
        worldFromRecord,
        storedWorld,
        describeWorld,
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

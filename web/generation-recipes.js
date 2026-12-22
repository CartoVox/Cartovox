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
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const settingCount = count => (count === 1 ? t('1 setting') : t('{count} settings', { count }));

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
      let settingsDraftTimer = null, draftFailed = false;
      globalThis.CartoVoxClose?.watch('settings-draft', () => settingsDraftReady
        && (settingsDraftTimer || draftFailed) && 'Advanced settings in Create', flushSettingsDraft);
      const lifecycleListeners = [];

      function setDraftStatus(message, stateName = '') {
        const host = doc.getElementById?.('settings-draft-status');
        if (!host) return;
        host.textContent = t(message || '');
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
          empty.textContent = t('No saved recipes yet.');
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
            : (count === 1 ? t('1 setting on {preset}', { preset: presetName(recipe.preset) })
              : t('{count} settings on {preset}', { count, preset: presetName(recipe.preset) }));
          load.title = recipe.id === selected
            ? t('This recipe is loaded on the sheet')
            : t('Load this recipe onto the Create sheet');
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
        if (Number.isInteger(world?.seed)) parts.push(t('seed {seed}', { seed: world.seed }));
        parts.push(settingCount(count));
        if (world?.brief) {
          parts.push(String(world.brief.thesis || '').trim()
            ? t('the brief and thesis') : t('the brief'));
        }
        const realms = world?.nation_brief?.realms?.length || 0;
        if (realms) parts.push(realms === 1 ? t('a realm roster of 1 realm')
          : t('a realm roster of {count} realms', { count: realms }));
        if (world?.tectonic_intent) parts.push(t('a tectonic intent'));
        if (world?.terrain_import?.data_url) {
          parts.push(world.terrain_import.drawn ? t('the drawn map') : t('the imported map'));
        } else if (world?.terrain_import) {
          parts.push(t('the map interpretation (map not kept)'));
        }
        if (world) {
          parts.push(world.tier === 'sketch' ? t('Sketch output')
            : world.tier === 'quick' ? t('Quick output') : t('full output'));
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
              problems: [t('That file is not valid JSON.')],
            };
          }
        }
        if (!source || typeof source !== 'object' || Array.isArray(source)) {
          return {
            recipe: null, notes,
            problems: [t('A recipe must be a JSON object.')],
          };
        }
        const name = cleanRecipeName(source.name) || 'Imported recipe';
        const presets = new Set((state.presets || []).map(preset => preset.id));
        let preset = typeof source.preset === 'string'
          ? source.preset : 'balanced';
        if (presets.size && !presets.has(preset)) {
          notes.push(t('Its preset "{preset}" is not one this CartoVox has, so Balanced is used instead.', { preset }));
          preset = 'balanced';
        }
        const overrides = {};
        const rawOverrides = source.overrides
          && typeof source.overrides === 'object'
          && !Array.isArray(source.overrides) ? source.overrides : null;
        if (!rawOverrides) {
          problems.push(t('That recipe has no settings in it.'));
        } else {
          Object.entries(rawOverrides).forEach(([field, value]) => {
            if (!/^[a-z][a-z0-9_]*$/.test(field)) {
              notes.push(t('"{name}" is not a setting name.', { name: cleanRecipeName(field) }));
              return;
            }
            if (value === null || typeof value === 'object') {
              notes.push(t('{field} was ignored: a setting cannot hold that.', { field }));
              return;
            }
            overrides[field] = value;
          });
          if (!Object.keys(overrides).length) {
            problems.push(t('None of its settings could be read.'));
          }
        }
        if ((existing || []).length >= MAX_RECIPES) {
          problems.push(t('You already have {count} recipes. Delete one first.', { count: MAX_RECIPES }));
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
        if (host) host.textContent = t(message || '');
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
          setRecipeStatus(t('Exported "{name}": {details} on the {preset} preset. Anyone with CartoVox can import it in Create — no worlds, no paths, nothing else.', {
            name: recipe.name, details: describeWorld(recipe.world, count), preset: recipe.preset }));
        } catch (_error) {
          setRecipeStatus('Could not start the download.');
        }
      }

      /* A recipe outlives the upload store's 24 hours, so a map (and its
         guide layers) small enough to keep travels inside it, read back
         from the upload; a larger one is left out, as before. */
      async function inlineUpload(entry) {
        if (!entry?.upload_id || entry.data_url || typeof fetch !== 'function') return entry;
        if (!(Number(entry.size) > 0) || Number(entry.size) * 4 / 3 > MAX_STORED_TERRAIN_BYTES) return entry;
        try {
          const response = await fetch(`/api/uploads/${encodeURIComponent(entry.upload_id)}/file`);
          if (!response.ok) return entry;
          const blob = await response.blob();
          const dataUrl = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result || ''));
            reader.onerror = () => reject(reader.error);
            reader.readAsDataURL(blob);
          });
          return { ...entry, data_url: dataUrl };
        } catch (_error) {
          return entry;
        }
      }

      async function inlineUploads(world) {
        const terrain = world?.terrain_import;
        if (!terrain) return world;
        const inlined = await inlineUpload(terrain);
        if (terrain.guides && typeof terrain.guides === 'object') {
          inlined.guides = { ...terrain.guides };
          for (const kind of ['height', 'biome', 'koppen', 'tectonic']) {
            if (inlined.guides[kind]) inlined.guides[kind] = await inlineUpload(inlined.guides[kind]);
          }
        }
        return { ...world, terrain_import: inlined };
      }

      async function saveCurrentRecipe() {
        const overrides = collectSettingsOverrides();
        const count = Object.keys(overrides).length;
        const world = collectWorldRecipe ? await inlineUploads(collectWorldRecipe()) : null;
        if (!count && !world) {
          setRecipeStatus(t('Nothing to save yet — this is the preset unchanged. Adjust a setting first.'));
          return;
        }
        const recipes = readRecipes();
        if (authoredRecipes().length >= MAX_RECIPES) {
          setRecipeStatus(t('You already have {count} recipes. Delete one from the World shape list before saving another.', { count: MAX_RECIPES }));
          return;
        }
        const preset = state.activePreset || 'balanced';
        const presetName = (state.presets || [])
          .find(row => row.id === preset)?.name || preset;
        const suggested = `${presetName} · ${count} change${
          count === 1 ? '' : 's'}`;
        const stored = world ? storedWorld(world) : null;
        const mapDropped = Boolean((world?.terrain_import?.data_url || world?.terrain_import?.upload_id)
          && !stored?.terrain_import?.data_url);
        const guidesDropped = !mapDropped && ['height', 'biome', 'koppen', 'tectonic'].some(kind =>
          (world?.terrain_import?.guides?.[kind]?.data_url || world?.terrain_import?.guides?.[kind]?.upload_id)
          && !stored?.terrain_import?.guides?.[kind]);
        const name = cleanRecipeName(await requestTextInput({
          title: 'Name this recipe',
          description: world
            ? t('Saves the whole Create sheet: {details} on {preset}. The settings are stored as changes, not the whole configuration, so the recipe keeps working if the preset itself is updated. Loading it later restores all of it; nothing generates until you ask.', {
              details: describeWorld(stored, count), preset: presetName })
              + (mapDropped ? ` ${t('The foundation map is too large to keep in the list; export the world itself to share it.')}` : '')
              + (guidesDropped ? ` ${t('Some of its guide layers are too large to keep in the list; add them again after loading it.')}` : '')
            : (count === 1
              ? t('1 setting changed from {preset}. The recipe stores those changes, not the whole configuration, so it keeps working if the preset itself is updated.', { preset: presetName })
              : t('{count} settings changed from {preset}. The recipe stores those changes, not the whole configuration, so it keeps working if the preset itself is updated.', { count, preset: presetName })),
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
        setRecipeStatus(t('Saved "{name}". It is listed below and in the World shape list; Export recipe writes it as a file.', { name })
          + (mapDropped ? ` ${t('The foundation map was not kept in the list.')}` : '')
          + (guidesDropped ? ` ${t('Some of its guide layers are too large to keep in the list; add them again after loading it.')}` : ''));
      }

      /* ---- one Import for both kinds of file ---------------------------- */

      async function importSettingsRecipe(raw) {
        const recipes = readRecipes();
        const check = validateRecipe(raw, authoredRecipes());
        if (!check.recipe) {
          setRecipeStatus([t('That recipe was not imported:'), ...check.problems]
            .join(' '));
          return null;
        }
        const fields = Object.keys(check.recipe.overrides).length;
        if (!await requestConfirmation({
          eyebrow: 'Import recipe',
          title: t('Import "{name}"?', { name: check.recipe.name }),
          description: (fields === 1
            ? t('1 setting on top of the {preset} preset. It is saved to your list and loaded onto the sheet; nothing generates until you ask.', { preset: check.recipe.preset })
            : t('{count} settings on top of the {preset} preset. It is saved to your list and loaded onto the sheet; nothing generates until you ask.', { count: fields, preset: check.recipe.preset }))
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
          setRecipeStatus(t('Loaded "{name}". Your recipe list is full, so it was not saved as a recipe.', { name: label }));
        }
        return result;
      }

      /* Parsed as data, then routed by what it is: a world recipe goes
         through the world-recipe importer, an older settings-only file
         through the settings validator. Choosing a file never changes the
         sheet on its own; both paths confirm first. */
      async function importRecipeText(text, fileName = '') {
        if (typeof text === 'string' && text.length > MAX_RECIPE_BYTES) {
          setRecipeStatus(t('That file is larger than the {size} MB a recipe may be.', {
            size: Math.round(MAX_RECIPE_BYTES / 1024 / 1024) }));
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

      function storeGenerationRecipe(record) {
        writeRecipes([record].concat(authoredRecipes()));
        renderPresetOptions();
        renderRecipeList();
        return record;
      }

      function rememberGenerationRecipe(preset, worldName) {
        const overrides = collectSettingsOverrides();
        if (!Object.keys(overrides).length) return null;
        const presetName = (state.presets || [])
          .find(row => row.id === preset)?.name || preset;
        const named = cleanRecipeName(worldName);
        const name = named ? t('Last generated · {name}', { name: named })
          : t('Last generated · from {name}', { name: presetName });
        return storeGenerationRecipe({
          schemaVersion: RECIPE_SCHEMA,
          id: AUTO_RECIPE_ID,
          name: cleanRecipeName(name),
          preset,
          overrides,
        });
      }

      function nameGenerationRecipe(record, worldName) {
        const named = cleanRecipeName(worldName);
        if (!named || record?.id !== AUTO_RECIPE_ID) return record;
        const name = cleanRecipeName(t('Last generated · {name}', { name: named }));
        return name === record.name ? record : storeGenerationRecipe({ ...record, name });
      }

      function writeSettingsDraft() {
        if (!settingsDraftReady) return;
        draftFailed = false;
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
          setDraftStatus(Object.keys(overrides).length === 1
            ? t('Draft saved locally · 1 change')
            : t('Draft saved locally · {count} changes', { count: Object.keys(overrides).length }), 'saved');
        } catch (_error) { draftFailed = true; }
      }

      function queueSettingsDraft() {
        if (settingsDraftTimer) cancel(settingsDraftTimer);
        settingsDraftTimer = schedule(() => { settingsDraftTimer = null; writeSettingsDraft(); }, 400);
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
        draftFailed = false;
        try { storage.removeItem?.(SETTINGS_DRAFT_KEY); }
        catch (_error) { /* Nothing to clear is the same outcome. */ }
        setDraftStatus('No unsaved Advanced changes.', 'empty');
      }

      async function restoreSettingsDraft() {
        // A change still waiting out the draft's debounce is newer than the
        // stored draft; restoring the older one would undo it (a guide's
        // strength moved just before Continue to Build was lost that way).
        if (settingsDraftTimer) flushSettingsDraft();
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
        setDraftStatus(count === 1
          ? t('Recovered 1 Advanced change from the temporary local draft.')
          : t('Recovered {count} Advanced changes from the temporary local draft.', { count }), 'recovered');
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
        text.textContent = count === 1
          ? t('Not what you wanted? The 1 setting behind this run are saved as "{name}", in the World shape list.', { name: record.name })
          : t('Not what you wanted? The {count} settings behind this run are saved as "{name}", in the World shape list.', { count, name: record.name });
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
          setRecipeStatus(t('Loaded "{name}" — {details}.', { name: recipe.name, details: describeWorld(recipe.world, count) }));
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
          ? (applied === 1
            ? t('Loaded "{name}" — 1 setting changed from its preset.', { name: recipe.name })
            : t('Loaded "{name}" — {count} settings changed from its preset.', { name: recipe.name, count: applied }))
          : t('Loaded "{name}" — {applied} of {asked} settings applied. The rest are no longer part of CartoVox.', {
            name: recipe.name, applied, asked }));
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
          title: count === 1 ? t('Discard 1 changed setting?')
            : t('Discard {count} changed settings?', { count }),
          description: t('{name} comes with its own value for every setting, so the {count} you changed cannot come with it. To keep them, cancel and use "Save as recipe" in Advanced Settings first.', {
            name: label, count }),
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
        nameGenerationRecipe,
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
